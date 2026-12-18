"""Design tokens and Qt-native QSS for the dark desktop theme."""
from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication, QWidget


class Colors:
    BG = "#0F1115"
    SURFACE = "#161920"
    SURFACE_2 = "#1E222C"
    INPUT = "#12151B"
    BORDER = "#272C38"
    BORDER_STRONG = "#343B4C"
    TEXT = "#E6EAF2"
    MUTED = "#8B93A7"
    SUBTLE = "#626A7D"
    ACCENT = "#E58E26"
    ACCENT_HOVER = "#F0A13B"
    ACCENT_PRESSED = "#C4781A"
    ACCENT_TEXT = "#1B1306"
    DANGER = "#EF4444"
    DANGER_HOVER = "#F87171"
    DANGER_BG = "#3A1F24"
    SUCCESS = "#22C55E"
    WARNING = "#F59E0B"
    HOVER = "#242A36"


RADIUS_CARD = 10
RADIUS_CONTROL = 6

_QSS_TEMPLATE = """
* {
    outline: none;
}
QMainWindow, QDialog, QWidget#root, QWidget#pageRoot {
    background-color: @BG@;
    color: @TEXT@;
}
QWidget {
    color: @TEXT@;
    font-size: 13px;
}
QFrame#topBar, QFrame#card, QFrame#previewCard, QFrame#infoCard, QFrame#coverageCard {
    background-color: @SURFACE@;
    border: 1px solid @BORDER@;
    border-radius: 10px;
}
QFrame#pathCapsule {
    background-color: @SURFACE_2@;
    border: 1px solid @BORDER@;
    border-radius: 6px;
}
QFrame#pathCapsule[clickable="true"]:hover {
    background-color: @HOVER@;
    border-color: @BORDER_STRONG@;
}
QLabel#muted, QLabel[muted="true"] {
    color: @MUTED@;
}
QLabel#subtle {
    color: @SUBTLE@;
}
QLabel#title {
    font-size: 18px;
    font-weight: 600;
    color: @TEXT@;
}
QLabel#sectionTitle {
    font-size: 14px;
    font-weight: 600;
    color: @TEXT@;
}
QLabel#brand {
    font-size: 14px;
    font-weight: 700;
    color: @TEXT@;
}
QLabel#mono, QLabel[mono="true"] {
    font-family: "Cascadia Mono", "Consolas", "DejaVu Sans Mono", monospace;
}
QLabel#navBadge {
    background-color: @DANGER@;
    color: #FFFFFF;
    border-radius: 9px;
    padding: 0px 5px;
    font-size: 11px;
    font-weight: 700;
}
QLabel#statusOk {
    color: @SUCCESS@;
}
QLabel#statusWarn {
    color: @WARNING@;
}
QLabel#statusError {
    color: @DANGER@;
}
QLabel#videoScreen {
    background-color: #090B0F;
    color: @MUTED@;
    border: 1px solid @BORDER@;
    border-radius: 6px;
}
QPushButton, QToolButton {
    background-color: @SURFACE_2@;
    color: @TEXT@;
    border: 1px solid @BORDER@;
    border-radius: 6px;
    padding: 6px 12px;
    min-height: 20px;
}
QPushButton:hover, QToolButton:hover {
    background-color: @HOVER@;
    border-color: @BORDER_STRONG@;
}
QPushButton:pressed, QToolButton:pressed {
    background-color: #191D26;
}
QPushButton:disabled, QToolButton:disabled {
    background-color: #171A21;
    border-color: #20242E;
    color: @SUBTLE@;
}
QPushButton[variant="primary"] {
    background-color: @ACCENT@;
    border-color: @ACCENT@;
    color: @ACCENT_TEXT@;
    font-weight: 600;
}
QPushButton[variant="primary"]:hover {
    background-color: @ACCENT_HOVER@;
    border-color: @ACCENT_HOVER@;
}
QPushButton[variant="primary"]:pressed {
    background-color: @ACCENT_PRESSED@;
    border-color: @ACCENT_PRESSED@;
}
QPushButton[variant="primary"]:disabled {
    background-color: #3A2D1C;
    border-color: #3A2D1C;
    color: #8B7657;
}
QPushButton[variant="dangerOutline"] {
    background-color: transparent;
    color: @DANGER@;
    border: 1px solid @DANGER@;
    font-weight: 600;
}
QPushButton[variant="dangerOutline"]:hover {
    background-color: @DANGER_BG@;
    border-color: @DANGER_HOVER@;
    color: @DANGER_HOVER@;
}
QPushButton[variant="ghost"], QToolButton[variant="ghost"] {
    background-color: transparent;
    border-color: transparent;
}
QPushButton[variant="ghost"]:hover, QToolButton[variant="ghost"]:hover {
    background-color: @SURFACE_2@;
    border-color: @BORDER@;
}
QPushButton[variant="icon"], QToolButton[variant="icon"] {
    padding: 6px;
    min-width: 30px;
    max-width: 34px;
    min-height: 30px;
    max-height: 34px;
}
QToolButton::menu-indicator {
    subcontrol-position: right center;
    right: 6px;
}
QLineEdit, QComboBox, QPlainTextEdit, QTextEdit, QListWidget, QTreeWidget, QTableWidget {
    background-color: @INPUT@;
    color: @TEXT@;
    border: 1px solid @BORDER@;
    border-radius: 6px;
    selection-background-color: #354052;
    selection-color: @TEXT@;
}
QLineEdit, QComboBox {
    padding: 6px 8px;
    min-height: 20px;
}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus, QTextEdit:focus, QListWidget:focus, QTreeWidget:focus, QTableWidget:focus {
    border-color: @ACCENT@;
}
QLineEdit:disabled, QComboBox:disabled {
    color: @SUBTLE@;
    background-color: #151820;
}
QComboBox::drop-down {
    border: none;
    width: 24px;
}
QComboBox QAbstractItemView {
    background-color: @SURFACE_2@;
    border: 1px solid @BORDER_STRONG@;
    color: @TEXT@;
    selection-background-color: #2C3442;
    outline: 0;
}
QPlainTextEdit, QTextEdit {
    padding: 4px;
}
QCheckBox {
    spacing: 7px;
    color: @TEXT@;
}
QCheckBox::indicator {
    width: 15px;
    height: 15px;
    border: 1px solid @BORDER_STRONG@;
    border-radius: 4px;
    background-color: @INPUT@;
}
QCheckBox::indicator:hover {
    border-color: @ACCENT@;
}
QCheckBox::indicator:checked {
    background-color: @ACCENT@;
    border-color: @ACCENT@;
}
QTableWidget {
    background-color: @SURFACE@;
    border: none;
    gridline-color: transparent;
}
QTableWidget::item {
    padding: 4px 8px;
    border: none;
}
QTableWidget::item:hover {
    background-color: #1B2029;
}
QTableWidget::item:selected {
    background-color: #262D3A;
    color: @TEXT@;
}
QHeaderView::section {
    background-color: #12151B;
    color: @MUTED@;
    border: none;
    border-bottom: 1px solid @BORDER@;
    padding: 8px 8px;
    font-size: 11px;
    font-weight: 600;
}
QTableCornerButton::section {
    background-color: #12151B;
    border: none;
}
QTreeWidget {
    background-color: @SURFACE@;
    border: none;
}
QTreeWidget::item {
    padding: 3px 4px;
    border-radius: 6px;
}
QTreeWidget::item:hover {
    background-color: @SURFACE_2@;
}
QTreeWidget::item:selected {
    background-color: #272E3C;
    color: @TEXT@;
}
QListWidget::item {
    padding: 6px 8px;
    border-radius: 5px;
}
QListWidget::item:hover {
    background-color: @SURFACE_2@;
}
QListWidget::item:selected {
    background-color: #2A3140;
    color: @TEXT@;
}
QTabWidget::pane {
    border: none;
    background: transparent;
}
QTabBar {
    background: transparent;
}
QTabBar::tab {
    background: transparent;
    color: @MUTED@;
    border: none;
    border-bottom: 2px solid transparent;
    padding: 9px 16px;
    margin-right: 2px;
    font-weight: 500;
}
QTabBar::tab:hover {
    color: @TEXT@;
    background-color: @SURFACE_2@;
}
QTabBar::tab:selected {
    color: @TEXT@;
    border-bottom: 2px solid @ACCENT@;
    font-weight: 600;
}
QTabWidget#mainTabs::pane {
    border: none;
    background: transparent;
}
QTabWidget#mainTabs > QTabBar::tab {
    padding: 10px 18px;
    font-size: 13px;
}
QTabWidget#detailTabs > QTabBar::tab {
    padding: 7px 12px;
    font-size: 12px;
}
QScrollArea {
    background: transparent;
    border: none;
}
QScrollArea > QWidget > QWidget {
    background: transparent;
}
QScrollBar:vertical {
    background: transparent;
    width: 9px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: #343B4C;
    border-radius: 3px;
    min-height: 28px;
}
QScrollBar::handle:vertical:hover {
    background: #4A546B;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: transparent;
}
QScrollBar:horizontal {
    background: transparent;
    height: 9px;
    margin: 2px;
}
QScrollBar::handle:horizontal {
    background: #343B4C;
    border-radius: 3px;
    min-width: 28px;
}
QScrollBar::handle:horizontal:hover {
    background: #4A546B;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: transparent;
}
QSplitter::handle {
    background-color: @BORDER@;
}
QSplitter::handle:horizontal {
    width: 1px;
    margin: 10px 4px;
}
QSplitter::handle:vertical {
    height: 1px;
    margin: 4px 10px;
}
QSplitter::handle:hover {
    background-color: @ACCENT@;
}
QProgressBar {
    background-color: #1A1E27;
    border: none;
    border-radius: 5px;
    color: @TEXT@;
    text-align: center;
    font-size: 11px;
    min-height: 10px;
}
QProgressBar::chunk {
    background-color: @ACCENT@;
    border-radius: 5px;
}
QMenu {
    background-color: @SURFACE_2@;
    border: 1px solid @BORDER_STRONG@;
    border-radius: 8px;
    padding: 5px;
}
QMenu::item {
    padding: 7px 14px;
    border-radius: 4px;
    color: @TEXT@;
}
QMenu::item:selected {
    background-color: #2D3544;
}
QMenu::separator {
    height: 1px;
    background: @BORDER@;
    margin: 4px 6px;
}
QToolTip {
    background-color: #0B0D11;
    color: @TEXT@;
    border: 1px solid @BORDER_STRONG@;
    padding: 5px 7px;
    border-radius: 4px;
}
QStatusBar {
    background-color: @SURFACE@;
    color: @MUTED@;
    border-top: 1px solid @BORDER@;
}
QStatusBar::item {
    border: none;
}
QPushButton[coverage="covered"] {
    background-color: #173A2A;
    border: 1px solid #2B6B4B;
    color: #B8F5D3;
    border-radius: 5px;
    padding: 4px 6px;
    text-align: center;
}
QPushButton[coverage="covered"]:hover {
    background-color: #1E4C37;
    border-color: @SUCCESS@;
}
QPushButton[coverage="conflict"] {
    background-color: #3D2D16;
    border: 1px solid #7A5A27;
    color: #F6D7A5;
    border-radius: 5px;
    padding: 4px 6px;
    text-align: center;
}
QPushButton[coverage="conflict"]:hover {
    background-color: #4D391C;
    border-color: @ACCENT@;
}
QPushButton[coverage="missing"] {
    background-color: #1B2029;
    border: 1px solid @BORDER@;
    color: @MUTED@;
    border-radius: 5px;
    padding: 4px 6px;
    text-align: center;
}
QPushButton[coverage="missing"]:hover {
    background-color: @SURFACE_2@;
    border-color: @BORDER_STRONG@;
    color: @TEXT@;
}
"""


def _render_qss() -> str:
    qss = _QSS_TEMPLATE
    tokens = {
        "BG": Colors.BG,
        "SURFACE": Colors.SURFACE,
        "SURFACE_2": Colors.SURFACE_2,
        "INPUT": Colors.INPUT,
        "BORDER": Colors.BORDER,
        "BORDER_STRONG": Colors.BORDER_STRONG,
        "TEXT": Colors.TEXT,
        "MUTED": Colors.MUTED,
        "SUBTLE": Colors.SUBTLE,
        "ACCENT": Colors.ACCENT,
        "ACCENT_HOVER": Colors.ACCENT_HOVER,
        "ACCENT_PRESSED": Colors.ACCENT_PRESSED,
        "ACCENT_TEXT": Colors.ACCENT_TEXT,
        "DANGER": Colors.DANGER,
        "DANGER_HOVER": Colors.DANGER_HOVER,
        "DANGER_BG": Colors.DANGER_BG,
        "SUCCESS": Colors.SUCCESS,
        "WARNING": Colors.WARNING,
        "HOVER": Colors.HOVER,
    }
    for key, value in tokens.items():
        qss = qss.replace(f"@{key}@", value)
    return qss


THEME_QSS = _render_qss()


def mono_font(size: int = 10) -> QFont:
    font = QFont()
    font.setFamilies(["Cascadia Mono", "Consolas", "DejaVu Sans Mono", "monospace"])
    font.setPointSize(size)
    return font


def apply_theme(app: QApplication) -> None:
    """Apply Fusion + dark palette + QSS once to the application."""
    app.setStyle("Fusion")
    font = QFont()
    font.setFamilies(["Segoe UI", "Microsoft YaHei UI", "Noto Sans CJK SC", "Sans Serif"])
    font.setPointSize(10)
    app.setFont(font)
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor(Colors.BG))
    palette.setColor(QPalette.ColorRole.WindowText, QColor(Colors.TEXT))
    palette.setColor(QPalette.ColorRole.Base, QColor(Colors.INPUT))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor(Colors.SURFACE))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(Colors.SURFACE_2))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor(Colors.TEXT))
    palette.setColor(QPalette.ColorRole.Text, QColor(Colors.TEXT))
    palette.setColor(QPalette.ColorRole.Button, QColor(Colors.SURFACE_2))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor(Colors.TEXT))
    palette.setColor(QPalette.ColorRole.BrightText, QColor("#FFFFFF"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(Colors.ACCENT))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor(Colors.ACCENT_TEXT))
    palette.setColor(QPalette.ColorRole.Link, QColor(Colors.ACCENT))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(Colors.SUBTLE))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(Colors.SUBTLE))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(Colors.SUBTLE))
    app.setPalette(palette)
    if app.styleSheet() != THEME_QSS:
        app.setStyleSheet(THEME_QSS)


def repolish(widget: QWidget) -> None:
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()
