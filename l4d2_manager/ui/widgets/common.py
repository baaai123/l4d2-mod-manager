"""Reusable widgets/delegates: path capsules, cards, switches, tree badges."""
from __future__ import annotations

import re
from typing import Any

from PySide6.QtCore import (
    QEvent,
    QModelIndex,
    QRect,
    QRectF,
    QSize,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QFontMetrics, QMouseEvent, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QWidget,
)

from .. import icons
from ..theme import Colors, mono_font, repolish

CATEGORY_NAME_ROLE = int(Qt.ItemDataRole.UserRole) + 20
CATEGORY_COUNT_ROLE = int(Qt.ItemDataRole.UserRole) + 21
CONFLICT_COUNT_ROLE = int(Qt.ItemDataRole.UserRole) + 22


class ElidedLabel(QLabel):
    """Single-line label that elides its full text and exposes a tooltip."""

    def __init__(
        self,
        text: str = "",
        *,
        mode: Qt.TextElideMode = Qt.TextElideMode.ElideMiddle,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._full_text = ""
        self._mode = mode
        self.setMinimumWidth(30)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.set_full_text(text)

    def set_full_text(self, text: str) -> None:
        self._full_text = str(text or "")
        self.setToolTip(self._full_text)
        self._update_elide()

    def full_text(self) -> str:
        return self._full_text

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self._update_elide()

    def _update_elide(self) -> None:
        width = max(20, self.width() - 2)
        elided = self.fontMetrics().elidedText(self._full_text, self._mode, width)
        if elided != self.text():
            self.setText(elided)


class PathCapsule(QFrame):
    """Icon + label + middle-elided path pill with full-path tooltip."""

    clicked = Signal()

    def __init__(
        self,
        label: str,
        icon_name: str,
        *,
        clickable: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("pathCapsule")
        self._clickable = clickable
        self.setProperty("clickable", "true" if clickable else "false")
        self.setFixedHeight(30)
        self.setMinimumWidth(150)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        if clickable:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 3, 8, 3)
        lay.setSpacing(6)
        self.icon_label = QLabel()
        self.icon_label.setFixedSize(16, 16)
        self.icon_label.setPixmap(icons.pixmap(icon_name, Colors.MUTED, 15))
        self.prefix_label = QLabel(label)
        self.prefix_label.setObjectName("muted")
        self.path_label = ElidedLabel("", mode=Qt.TextElideMode.ElideMiddle)
        self.path_label.setFont(mono_font(9))
        self.path_label.setObjectName("mono")
        lay.addWidget(self.icon_label)
        lay.addWidget(self.prefix_label)
        lay.addWidget(self.path_label, 1)
        self.set_path("", "未设置")

    def set_path(self, path: str, fallback: str = "未设置") -> None:
        full = str(path or "")
        display = full or fallback
        self.path_label.set_full_text(display)
        self.setToolTip(full or fallback)
        self.setProperty("missing", "true" if not full else "false")
        repolish(self)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if self._clickable and event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class Card(QFrame):
    def __init__(self, object_name: str = "card", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName(object_name)
        self.setFrameShape(QFrame.Shape.NoFrame)


class SwitchCheckBox(QCheckBox):
    """Checkbox painted as an iOS/Win11 style toggle switch."""

    def __init__(self, text: str = "", parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QSize:  # type: ignore[override]
        fm = QFontMetrics(self.font())
        return QSize(fm.horizontalAdvance(self.text()) + 52, 28)

    def minimumSizeHint(self) -> QSize:  # type: ignore[override]
        return self.sizeHint()

    def hitButton(self, pos) -> bool:  # type: ignore[override]
        return self.rect().contains(pos)

    def paintEvent(self, event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        enabled = self.isEnabled()
        checked = self.isChecked()
        h = self.height()
        track_w, track_h = 34, 18
        x = 1.0
        y = (h - track_h) / 2.0
        track_color = QColor(Colors.ACCENT if checked else "#303747")
        if not enabled:
            track_color.setAlpha(110)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(track_color)
        painter.drawRoundedRect(QRectF(x, y, track_w, track_h), 9, 9)
        thumb_d = 14.0
        thumb_x = x + (track_w - thumb_d - 2.0 if checked else 2.0)
        thumb_y = y + (track_h - thumb_d) / 2.0
        thumb_color = QColor("#F8FAFC" if checked else "#B8C0D0")
        if not enabled:
            thumb_color.setAlpha(160)
        painter.setBrush(thumb_color)
        painter.drawEllipse(QRectF(thumb_x, thumb_y, thumb_d, thumb_d))
        text_color = QColor(Colors.TEXT if enabled else Colors.SUBTLE)
        painter.setPen(text_color)
        painter.setFont(self.font())
        text_rect = self.rect().adjusted(int(x + track_w + 9), 0, 0, 0)
        painter.drawText(
            text_rect,
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            self.text(),
        )
        painter.end()


class RoundedImageLabel(QLabel):
    """Cover image with rounded clipping and a subtle 1px border."""

    def __init__(self, placeholder: str = "无封面", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._placeholder = placeholder
        self._pixmap: QPixmap | None = None
        self.setMinimumSize(120, 140)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def set_image(self, pixmap: QPixmap | None) -> None:
        self._pixmap = pixmap if pixmap is not None and not pixmap.isNull() else None
        self.update()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = self.rect().adjusted(0, 0, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(QRectF(rect), 8, 8)
        painter.save()
        painter.setClipPath(path)
        painter.fillRect(rect, QColor(Colors.SURFACE_2))
        if self._pixmap is not None:
            scaled = self._pixmap.scaled(
                rect.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            px = rect.x() + (rect.width() - scaled.width()) // 2
            py = rect.y() + (rect.height() - scaled.height()) // 2
            painter.drawPixmap(px, py, scaled)
        else:
            painter.setPen(QColor(Colors.SUBTLE))
            painter.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), self._placeholder)
        painter.restore()
        painter.setPen(QPen(QColor(Colors.BORDER), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(rect), 8, 8)
        painter.end()


def make_button(
    text: str,
    *,
    icon_name: str | None = None,
    variant: str | None = None,
    icon_color: str | None = None,
    tooltip: str = "",
) -> QPushButton:
    btn = QPushButton(text)
    if variant:
        btn.setProperty("variant", variant)
    if icon_name:
        color = icon_color or (Colors.ACCENT_TEXT if variant == "primary" else Colors.TEXT)
        btn.setIcon(icons.icon(icon_name, color, 15))
        btn.setIconSize(QSize(15, 15))
    if tooltip:
        btn.setToolTip(tooltip)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    return btn


def icon_button(
    icon_name: str,
    tooltip: str,
    *,
    variant: str = "icon",
    color: str = Colors.MUTED,
    size: int = 32,
) -> QPushButton:
    btn = QPushButton()
    btn.setProperty("variant", variant)
    btn.setIcon(icons.icon(icon_name, color, 16))
    btn.setIconSize(QSize(16, 16))
    btn.setFixedSize(size, size)
    btn.setToolTip(tooltip)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    return btn


class CategoryTreeDelegate(QStyledItemDelegate):
    """Paints category name + muted count badge with rounded selection."""

    _COUNT_RE = re.compile(r"^(.*?)\s*\((\d+)\)\s*$")

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        inner = option.rect.adjusted(3, 2, -4, -2)
        if selected:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#272E3C"))
            painter.drawRoundedRect(QRectF(inner), 6, 6)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(Colors.ACCENT))
            painter.drawRoundedRect(QRectF(inner.left(), inner.top() + 5, 2.5, inner.height() - 10), 1.2, 1.2)
        elif hovered:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(Colors.SURFACE_2))
            painter.drawRoundedRect(QRectF(inner), 6, 6)

        name = index.data(CATEGORY_NAME_ROLE)
        count = index.data(CATEGORY_COUNT_ROLE)
        if name is None:
            text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")
            m = self._COUNT_RE.match(text)
            name = m.group(1) if m else text
            count = int(m.group(2)) if m else 0
        if count is None:
            count = 0
        fm = option.fontMetrics
        icon_size = 15
        icon_left = inner.left() + 6
        icon_top = inner.top() + (inner.height() - icon_size) // 2
        pm = icons.pixmap("folder", Colors.ACCENT if selected else Colors.MUTED, icon_size)
        painter.drawPixmap(QRect(icon_left, icon_top, icon_size, icon_size), pm)

        badge_text = str(int(count))
        badge_w = max(22, fm.horizontalAdvance(badge_text) + 12)
        badge_h = 18
        badge_rect = QRect(
            inner.right() - badge_w - 5,
            inner.top() + (inner.height() - badge_h) // 2,
            badge_w,
            badge_h,
        )
        text_left = icon_left + icon_size + 7
        text_width = max(0, badge_rect.left() - text_left - 6)
        elided = fm.elidedText(str(name), Qt.TextElideMode.ElideRight, text_width)
        painter.setPen(QColor(Colors.TEXT if (selected or hovered) else "#C9D0DD"))
        painter.setFont(option.font)
        painter.drawText(
            QRect(text_left, inner.top(), text_width, inner.height()),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            elided,
        )

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 20 if selected else 13))
        painter.drawRoundedRect(QRectF(badge_rect), 9, 9)
        painter.setPen(QColor(Colors.MUTED))
        badge_font = option.font
        badge_font.setPointSize(max(7, badge_font.pointSize() - 1))
        painter.setFont(badge_font)
        painter.drawText(badge_rect, int(Qt.AlignmentFlag.AlignCenter), badge_text)
        painter.restore()

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        name = str(index.data(CATEGORY_NAME_ROLE) or index.data(Qt.ItemDataRole.DisplayRole) or "")
        fm = option.fontMetrics
        return QSize(fm.horizontalAdvance(name) + 78, 28)


def _check_state_checked(state: Any) -> bool:
    try:
        return int(state) == int(Qt.CheckState.Checked.value)
    except (TypeError, ValueError):
        return state == Qt.CheckState.Checked


class ModToggleDelegate(QStyledItemDelegate):
    """Paints the enabled column as a compact toggle switch."""

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        checked = _check_state_checked(index.data(Qt.ItemDataRole.CheckStateRole))
        enabled = bool(option.state & QStyle.StateFlag.State_Enabled)
        rect = option.rect
        track_w, track_h = 32, 18
        x = rect.x() + (rect.width() - track_w) // 2
        y = rect.y() + (rect.height() - track_h) // 2
        track = QColor(Colors.ACCENT if checked else "#303747")
        if not enabled:
            track.setAlpha(110)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(track)
        painter.drawRoundedRect(QRectF(x, y, track_w, track_h), 9, 9)
        d = 14
        tx = x + (track_w - d - 2 if checked else 2)
        ty = y + (track_h - d) // 2
        thumb = QColor("#F8FAFC" if checked else "#B8C0D0")
        if not enabled:
            thumb.setAlpha(160)
        painter.setBrush(thumb)
        painter.drawEllipse(QRectF(tx, ty, d, d))
        painter.restore()

    def editorEvent(self, event, model, option, index) -> bool:  # type: ignore[override]
        if event.type() == QEvent.Type.MouseButtonRelease:
            if option.rect.contains(event.position().toPoint()):
                checked = _check_state_checked(index.data(Qt.ItemDataRole.CheckStateRole))
                new_state = Qt.CheckState.Unchecked if checked else Qt.CheckState.Checked
                model.setData(index, new_state, Qt.ItemDataRole.CheckStateRole)
                return True
        return False

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return QSize(56, 38)


class ConflictBadgeDelegate(QStyledItemDelegate):
    """Paints the conflict count as a rounded red-tinted capsule."""

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        count = index.data(CONFLICT_COUNT_ROLE)
        if count is None:
            try:
                count = int(index.data(Qt.ItemDataRole.DisplayRole) or 0)
            except (TypeError, ValueError):
                count = 0
        count = int(count or 0)
        rect = option.rect
        text = str(count)
        fm = QFontMetrics(option.font)
        pill_w = max(28, fm.horizontalAdvance(text) + 16)
        pill_h = 20
        pill = QRect(rect.x() + (rect.width() - pill_w) // 2, rect.y() + (rect.height() - pill_h) // 2, pill_w, pill_h)
        if count > 0:
            painter.setPen(QPen(QColor(239, 68, 68, 130), 1))
            painter.setBrush(QColor(239, 68, 68, 42))
            painter.drawRoundedRect(QRectF(pill), 10, 10)
            font = option.font
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QColor("#FCA5A5"))
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 8))
            painter.drawRoundedRect(QRectF(pill), 10, 10)
            painter.setPen(QColor(Colors.SUBTLE))
            painter.setFont(option.font)
        painter.drawText(pill, int(Qt.AlignmentFlag.AlignCenter), text)
        painter.restore()

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return QSize(62, 38)
