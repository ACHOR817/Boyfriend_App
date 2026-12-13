"""Configuration persistence, PyInstaller-safe paths, and dark-mode Role Setup Modal."""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, Optional

VALID_ROLES = ("deku", "bakugo")
DEFAULT_IDLE_TIMEOUT_MINUTES = 15

IS_WINDOWS = sys.platform == "win32"
IS_MACOS = sys.platform == "darwin"

UI_FONT_FAMILY = "Helvetica Neue" if IS_MACOS else "Segoe UI"
EMOJI_FONT_FAMILY = "Apple Color Emoji" if IS_MACOS else "Segoe UI Emoji"

ROLE_THEMES: Dict[str, Dict[str, str]] = {
    "deku": {
        "name": "Deku",
        "accent": "#10B981",
        "accent_hover": "#059669",
        "accent_soft": "rgba(16, 185, 129, 0.18)",
        "border": "#34D399",
        "tagline": "Emerald Hero · Displays Chibi Bakugo",
        "emoji": "⚡",
    },
    "bakugo": {
        "name": "Bakugo",
        "accent": "#F97316",
        "accent_hover": "#EA580C",
        "accent_soft": "rgba(249, 115, 22, 0.18)",
        "border": "#FB923C",
        "tagline": "Explosion Hero · Displays Chibi Deku",
        "emoji": "💥",
    },
}


def get_app_dir() -> Path:
    """Return writable data directory for config.json and user asset overrides.

    - Dev/source runs (Windows & macOS): repository root folder.
    - Frozen Windows (.exe): directory beside HeroPet.exe.
    - Frozen macOS (.app): ~/Library/Application Support/HeroPet (writable even in /Applications).
    """
    if getattr(sys, "frozen", False):
        if IS_MACOS:
            app_support = Path.home() / "Library" / "Application Support" / "HeroPet"
            app_support.mkdir(parents=True, exist_ok=True)
            return app_support
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def get_bundle_dir() -> Path:
    """Return read-only PyInstaller _MEIPASS bundle directory when frozen, else repo root."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(getattr(sys, "_MEIPASS")).resolve()
    return Path(__file__).resolve().parent


def get_assets_dir() -> Path:
    """Return the active assets directory, preferring external overrides over bundled assets."""
    external_assets = get_app_dir() / "assets"
    bundled_assets = get_bundle_dir() / "assets"
    if external_assets.exists() and any(external_assets.rglob("*.gif")):
        return external_assets
    if bundled_assets.exists():
        return bundled_assets
    return external_assets


def get_sprite_path(character: str, state: str) -> Path:
    """Resolve sprite path, allowing custom GIF overrides outside the executable/app bundle."""
    rel = Path("assets") / character / f"{state}.gif"
    external = get_app_dir() / rel
    if external.exists() and external.stat().st_size > 0:
        return external
    bundled = get_bundle_dir() / rel
    if bundled.exists() and bundled.stat().st_size > 0:
        return bundled
    return external


def normalize_firebase_url(url: str) -> str:
    """Normalize a Firebase Realtime Database URL by stripping whitespace and trailing slashes."""
    cleaned = (url or "").strip().rstrip("/")
    if cleaned.endswith(".json"):
        cleaned = cleaned[:-5].rstrip("/")
    return cleaned


@dataclass
class AppConfig:
    """Persisted HeroPet user configuration (stored in local config.json, excluded from Git)."""

    role: str = "deku"
    firebase_url: str = ""
    perch_mode: bool = False
    idle_timeout_minutes: int = DEFAULT_IDLE_TIMEOUT_MINUTES
    pet_position: Optional[Dict[str, int]] = None

    def __post_init__(self) -> None:
        self.role = self.role.lower().strip()
        if self.role not in VALID_ROLES:
            self.role = "deku"
        self.firebase_url = normalize_firebase_url(self.firebase_url)
        try:
            self.idle_timeout_minutes = max(1, int(self.idle_timeout_minutes))
        except (TypeError, ValueError):
            self.idle_timeout_minutes = DEFAULT_IDLE_TIMEOUT_MINUTES

    @property
    def partner_character(self) -> str:
        """Selecting Deku displays Bakugo on screen, and vice versa."""
        return "bakugo" if self.role == "deku" else "deku"

    @property
    def listen_path(self) -> str:
        """Firebase path this client listens to for incoming partner signals."""
        return "/signals/to_deku" if self.role == "deku" else "/signals/to_bakugo"

    @property
    def send_path(self) -> str:
        """Firebase path this client writes to when signaling the partner."""
        return "/signals/to_bakugo" if self.role == "deku" else "/signals/to_deku"

    @property
    def is_firebase_configured(self) -> bool:
        """Return True if a real Firebase Realtime Database URL is configured."""
        url = self.firebase_url.lower()
        if not (url.startswith("https://") or url.startswith("http://")):
            return False
        if "your-project-id" in url or "example.com" in url:
            return False
        return True

    def swap_role(self) -> str:
        """Swap active role between 'deku' and 'bakugo' and return the new role."""
        self.role = "bakugo" if self.role == "deku" else "deku"
        return self.role

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AppConfig":
        pos = data.get("pet_position")
        if isinstance(pos, dict) and "x" in pos and "y" in pos:
            try:
                pos = {"x": int(pos["x"]), "y": int(pos["y"])}
            except (TypeError, ValueError):
                pos = None
        else:
            pos = None
        return cls(
            role=str(data.get("role", "deku")),
            firebase_url=str(data.get("firebase_url", "")),
            perch_mode=bool(data.get("perch_mode", False)),
            idle_timeout_minutes=int(data.get("idle_timeout_minutes", DEFAULT_IDLE_TIMEOUT_MINUTES)),
            pet_position=pos,
        )


class ConfigManager:
    """Loads and saves HeroPet's local config.json file."""

    def __init__(self, config_path: Optional[Path | str] = None) -> None:
        self.path: Path = Path(config_path) if config_path else (get_app_dir() / "config.json")

    def exists(self) -> bool:
        return self.path.exists() and self.path.stat().st_size > 0

    def load(self) -> Optional[AppConfig]:
        if not self.exists():
            return None
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return None
            return AppConfig.from_dict(raw)
        except (OSError, json.JSONDecodeError, ValueError):
            return None

    def save(self, config: AppConfig) -> Path:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(config.to_dict(), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return self.path


# ---------------------------------------------------------------------------
# First-Launch Dark-Mode "WHO ARE YOU?" Role Setup Modal (PyQt6)
# ---------------------------------------------------------------------------
try:
    from PyQt6.QtCore import Qt, pyqtSignal
    from PyQt6.QtGui import QColor, QFont
    from PyQt6.QtWidgets import (
        QDialog,
        QFrame,
        QGraphicsDropShadowEffect,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QPushButton,
        QVBoxLayout,
        QWidget,
    )

    def get_overlay_window_flags(click_through: bool = False) -> Qt.WindowType:
        """Return cross-platform frameless always-on-top flags for Windows & macOS.

        On Windows, Qt.WindowType.Tool keeps the pet out of Alt-Tab and the taskbar.
        On macOS, omitting Tool avoids NSPanel auto-hiding when other apps take focus.
        """
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        if not IS_MACOS:
            flags |= Qt.WindowType.Tool
        if click_through:
            flags |= Qt.WindowType.WindowTransparentForInput
        return flags

    class RoleCard(QFrame):
        """Selectable hero card for Deku (Emerald Green) or Bakugo (Fiery Orange)."""

        clicked = pyqtSignal(str)

        def __init__(self, role: str, parent: Optional[QWidget] = None) -> None:
            super().__init__(parent)
            self.role = role
            self.theme = ROLE_THEMES[role]
            self._selected = False
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setFixedSize(215, 152)

            layout = QVBoxLayout(self)
            layout.setContentsMargins(16, 16, 16, 16)
            layout.setSpacing(6)

            badge = QLabel(self.theme["emoji"])
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setFont(QFont(EMOJI_FONT_FAMILY, 28))
            badge.setStyleSheet("background: transparent; border: none;")

            title = QLabel(f"I AM {self.theme['name'].upper()}")
            title.setAlignment(Qt.AlignmentFlag.AlignCenter)
            title.setFont(QFont(UI_FONT_FAMILY, 13, QFont.Weight.Bold))
            title.setStyleSheet(f"color: {self.theme['border']}; background: transparent; border: none;")

            partner = "Bakugo" if role == "deku" else "Deku"
            subtitle = QLabel(f"Displays Chibi {partner}\non your desktop")
            subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
            subtitle.setWordWrap(True)
            subtitle.setFont(QFont(UI_FONT_FAMILY, 9))
            subtitle.setStyleSheet("color: #CBD5E1; background: transparent; border: none;")

            layout.addWidget(badge)
            layout.addWidget(title)
            layout.addWidget(subtitle)
            layout.addStretch()

            self._shadow = QGraphicsDropShadowEffect(self)
            self._shadow.setBlurRadius(22)
            self._shadow.setOffset(0, 4)
            self.setGraphicsEffect(self._shadow)

            self.set_selected(False)

        def set_selected(self, selected: bool) -> None:
            self._selected = selected
            accent = self.theme["accent"]
            border = self.theme["border"]
            soft = self.theme["accent_soft"]

            if selected:
                self.setStyleSheet(
                    f"""
                    RoleCard {{
                        background-color: {soft};
                        border: 2px solid {border};
                        border-radius: 16px;
                    }}
                    """
                )
                glow = QColor(accent)
                glow.setAlpha(125)
                self._shadow.setColor(glow)
                self._shadow.setBlurRadius(28)
            else:
                self.setStyleSheet(
                    f"""
                    RoleCard {{
                        background-color: rgba(30, 41, 59, 0.85);
                        border: 1.5px solid rgba(148, 163, 184, 0.22);
                        border-radius: 16px;
                    }}
                    RoleCard:hover {{
                        background-color: rgba(51, 65, 85, 0.92);
                        border: 1.5px solid {accent};
                    }}
                    """
                )
                self._shadow.setColor(QColor(0, 0, 0, 90))
                self._shadow.setBlurRadius(14)

        def mousePressEvent(self, event) -> None:  # type: ignore[override]
            if event.button() == Qt.MouseButton.LeftButton:
                self.clicked.emit(self.role)
            super().mousePressEvent(event)

    class RoleSetupDialog(QDialog):
        """First-launch dark-mode modal asking 'WHO ARE YOU?' + Firebase RTDB URL."""

        def __init__(
            self,
            existing_config: Optional[AppConfig] = None,
            parent: Optional[QWidget] = None,
        ) -> None:
            super().__init__(parent)
            self.setWindowTitle("HeroPet · First-Time Setup")
            self.setModal(True)
            self.setFixedSize(500, 440)
            self.setWindowFlags(
                Qt.WindowType.Dialog
                | Qt.WindowType.WindowTitleHint
                | Qt.WindowType.WindowCloseButtonHint
            )
            self.setStyleSheet(
                """
                QDialog {
                    background-color: #0B1120;
                    color: #F8FAFC;
                }
                QLabel {
                    color: #F8FAFC;
                    background: transparent;
                }
                QLineEdit {
                    background-color: #162032;
                    color: #F8FAFC;
                    border: 1.5px solid rgba(148, 163, 184, 0.28);
                    border-radius: 10px;
                    padding: 10px 12px;
                    font-size: 12px;
                    selection-background-color: #10B981;
                }
                QLineEdit:focus {
                    border: 1.5px solid #38BDF8;
                }
                """
            )

            self._selected_role = existing_config.role if existing_config else "deku"
            self._existing_config = existing_config
            self.result_config: Optional[AppConfig] = None

            root = QVBoxLayout(self)
            root.setContentsMargins(26, 24, 26, 22)
            root.setSpacing(14)

            # Heading
            heading = QLabel("WHO ARE YOU?")
            heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
            heading.setFont(QFont(UI_FONT_FAMILY, 20, QFont.Weight.ExtraBold))
            heading.setStyleSheet("color: #F8FAFC; letter-spacing: 2px;")

            sub = QLabel("Pick your hero identity to sync two-way desktop pets with your partner.")
            sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
            sub.setFont(QFont(UI_FONT_FAMILY, 9.5))
            sub.setStyleSheet("color: #94A3B8;")

            root.addWidget(heading)
            root.addWidget(sub)

            # Role Cards Row
            cards_row = QHBoxLayout()
            cards_row.setSpacing(16)
            self.deku_card = RoleCard("deku", self)
            self.bakugo_card = RoleCard("bakugo", self)
            self.deku_card.clicked.connect(self._on_role_selected)
            self.bakugo_card.clicked.connect(self._on_role_selected)
            cards_row.addWidget(self.deku_card)
            cards_row.addWidget(self.bakugo_card)
            root.addLayout(cards_row)

            # Live channel hint
            self.channel_hint = QLabel()
            self.channel_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.channel_hint.setFont(QFont(UI_FONT_FAMILY, 8.5))
            self.channel_hint.setStyleSheet("color: #64748B;")
            root.addWidget(self.channel_hint)

            # Firebase URL input
            url_label = QLabel("Firebase Realtime Database URL")
            url_label.setFont(QFont(UI_FONT_FAMILY, 9.5, QFont.Weight.DemiBold))
            url_label.setStyleSheet("color: #E2E8F0;")
            root.addWidget(url_label)

            self.url_input = QLineEdit(self)
            self.url_input.setPlaceholderText("https://your-project-default-rtdb.firebaseio.com  (optional for solo test)")
            if existing_config and existing_config.firebase_url:
                self.url_input.setText(existing_config.firebase_url)
            root.addWidget(self.url_input)

            self.error_label = QLabel("")
            self.error_label.setFont(QFont(UI_FONT_FAMILY, 8.5))
            self.error_label.setStyleSheet("color: #FB7185;")
            self.error_label.setFixedHeight(16)
            root.addWidget(self.error_label)

            # Launch Button
            self.launch_btn = QPushButton("Launch HeroPet")
            self.launch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self.launch_btn.setFixedHeight(42)
            self.launch_btn.setFont(QFont(UI_FONT_FAMILY, 11, QFont.Weight.Bold))
            self.launch_btn.clicked.connect(self._on_confirm)
            root.addWidget(self.launch_btn)

            self._on_role_selected(self._selected_role)

        def _on_role_selected(self, role: str) -> None:
            self._selected_role = role
            self.deku_card.set_selected(role == "deku")
            self.bakugo_card.set_selected(role == "bakugo")

            theme = ROLE_THEMES[role]
            listen_p = "/signals/to_deku" if role == "deku" else "/signals/to_bakugo"
            send_p = "/signals/to_bakugo" if role == "deku" else "/signals/to_deku"
            self.channel_hint.setText(f"Listens on {listen_p}  ·  Sends to {send_p}")

            self.launch_btn.setStyleSheet(
                f"""
                QPushButton {{
                    background-color: {theme['accent']};
                    color: #0B1120;
                    border: none;
                    border-radius: 11px;
                    font-weight: 700;
                }}
                QPushButton:hover {{
                    background-color: {theme['accent_hover']};
                    color: #FFFFFF;
                }}
                """
            )

        def _on_confirm(self) -> None:
            raw_url = normalize_firebase_url(self.url_input.text())
            if raw_url and not (raw_url.startswith("https://") or raw_url.startswith("http://")):
                self.error_label.setText("Firebase URL must start with https:// (or leave blank for local mode).")
                return

            prev = self._existing_config
            self.result_config = AppConfig(
                role=self._selected_role,
                firebase_url=raw_url,
                perch_mode=prev.perch_mode if prev else False,
                idle_timeout_minutes=prev.idle_timeout_minutes if prev else DEFAULT_IDLE_TIMEOUT_MINUTES,
                pet_position=prev.pet_position if prev else None,
            )
            self.accept()

except ImportError:  # Allows importing ConfigManager / AppConfig without PyQt6 installed
    get_overlay_window_flags = None  # type: ignore[assignment]
    RoleCard = None  # type: ignore[assignment,misc]
    RoleSetupDialog = None  # type: ignore[assignment,misc]
