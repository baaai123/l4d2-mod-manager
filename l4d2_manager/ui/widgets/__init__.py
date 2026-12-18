"""Reusable PySide6 widgets for the manager UI."""
from .audio import AudioController
from .common import (
    CATEGORY_COUNT_ROLE,
    CATEGORY_NAME_ROLE,
    CONFLICT_COUNT_ROLE,
    Card,
    CategoryTreeDelegate,
    ConflictBadgeDelegate,
    ElidedLabel,
    ModToggleDelegate,
    PathCapsule,
    RoundedImageLabel,
    SwitchCheckBox,
    icon_button,
    make_button,
)

__all__ = [
    "AudioController", "CATEGORY_COUNT_ROLE", "CATEGORY_NAME_ROLE",
    "CONFLICT_COUNT_ROLE", "Card", "CategoryTreeDelegate",
    "ConflictBadgeDelegate", "ElidedLabel", "ModToggleDelegate",
    "PathCapsule", "RoundedImageLabel", "SwitchCheckBox", "icon_button",
    "make_button",
]
