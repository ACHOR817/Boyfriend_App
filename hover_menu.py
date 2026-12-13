"""Hover-only glassmorphic popup menu for HeroPet states, harassment mechanics, and role swap."""

from __future__ import annotations

from typing import Dict, Optional, Tuple, TYPE_CHECKING

from PyQt6.QtCore import QPoint, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QApplication, QBrush, QColor, QFont, QLinearGradient, QPainter, QPen
from PyQt6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from config_manager import ROLE_THEMES

if TYPE_CHECKING:
    from pet_window import PetWindow

ACTIVE_STATE_BUTTONS: Tuple[Tuple[str, str, str], ...] = (
    ("happy", "😊", "Happy"),
    ("angry", "💢", "Angry"),
    ("sleepy", "💤", "Sleepy"),
    ("sad", "😢", "Sad"),
    ("jealous", "😒", "Jealous"),
    ("eating", "🍜", "Eating"),
    ("gaming", "🎮", "Gaming"),
    ("trolling", "😈", "Trolling"),
)

STATUS_META: Dict[str, Tuple[str, str]] = {
    "connected": ("#10B981", "Live"),
    "connecting": ("#F59E0B", "Syncing"),
    "local": ("#38BDF8", "Local"),
    "offline": ("#FB7185", "Offline"),
    "error": ("#EF4444", "Error"),
}


class HoverMenu(QWidget):
    """Compact dark translucent glassmorphic menu revealed exclusively on mouse hover."""

    state_triggered = pyqtSignal(str)
    perch_toggled = pyqtSignal(bool)
    hijack_triggered = pyqtSignal()
    stickers_triggered = pyqtSignal()
    note_submitted = pyqtSignal(str)
    swap_role_requested = pyqtSignal()

    def __init__(self, pet_window: "PetWindow", role: str = "deku", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._pet = pet_window
        self._role = role
        self._current_state = "idle"
        self._perch_active = False
        self._status = "local"
        self._is_hovered = False
        self._note_open = False

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)

        # Grace timer prevents menu flicker when moving cursor from pet up into the menu
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.setInterval(260)
        self._hide_timer.timeout.connect(self._hide_if_unhovered)

        self._state_buttons: Dict[str, QPushButton] = {}
        self._build_ui()
        self.apply_role_theme(role)
        self.set_connection_status("local")
        self.hide()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 11, 12, 12)
        root.setSpacing(8)

        # -- Header Row: Status Dot + Role Summary + Swap Role Button --------
        header = QHBoxLayout()
        header.setSpacing(6)

        self._status_dot = QLabel("●")
        self._status_dot.setFont(QFont("Segoe UI", 9))
        self._status_dot.setStyleSheet("background: transparent;")

        self._title_lbl = QLabel()
        self._title_lbl.setFont(QFont("Segoe UI", 8.5, QFont.Weight.Bold))
        self._title_lbl.setStyleSheet("color: #F1F5F9; background: transparent;")

        self._swap_btn = QPushButton("⇄ Swap")
        self._swap_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._swap_btn.setFixedHeight(22)
        self._swap_btn.setToolTip("Swap between Deku and Bakugo")
        self._swap_btn.clicked.connect(self.swap_role_requested.emit)

        header.addWidget(self._status_dot)
        header.addWidget(self._title_lbl, 1)
        header.addWidget(self._swap_btn)
        root.addLayout(header)

        # -- 8 Active State Triggers (2x4 Grid) ------------------------------
        states_grid = QGridLayout()
        states_grid.setSpacing(5)
        for idx, (state_key, emoji, label) in enumerate(ACTIVE_STATE_BUTTONS):
            btn = QPushButton(f"{emoji} {label}")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFixedHeight(27)
            btn.setFont(QFont("Segoe UI", 8.5, QFont.Weight.DemiBold))
            btn.clicked.connect(lambda _checked=False, s=state_key: self._on_state_clicked(s))
            self._state_buttons[state_key] = btn
            states_grid.addWidget(btn, idx // 4, idx % 4)
        root.addLayout(states_grid)

        # -- Harassment & Mode Action Buttons (2x2 Grid) ---------------------
        actions_grid = QGridLayout()
        actions_grid.setSpacing(5)

        self._perch_btn = QPushButton("📌 Perch Mode")
        self._perch_btn.setCheckable(True)
        self._perch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._perch_btn.setFixedHeight(28)
        self._perch_btn.setFont(QFont("Segoe UI", 8.5, QFont.Weight.Bold))
        self._perch_btn.setToolTip("Snap pet onto the top edge of the active window")
        self._perch_btn.toggled.connect(self._on_perch_toggled)

        self._hijack_btn = QPushButton("🖱 Hijack Cursor")
        self._hijack_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hijack_btn.setFixedHeight(28)
        self._hijack_btn.setFont(QFont("Segoe UI", 8.5, QFont.Weight.Bold))
        self._hijack_btn.setToolTip("Pet chases and gently nudges mouse cursor for 3.5s")
        self._hijack_btn.clicked.connect(self.hijack_triggered.emit)

        self._stickers_btn = QPushButton("✨ Drop Stickers")
        self._stickers_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._stickers_btn.setFixedHeight(28)
        self._stickers_btn.setFont(QFont("Segoe UI", 8.5, QFont.Weight.Bold))
        self._stickers_btn.clicked.connect(self.stickers_triggered.emit)

        self._note_toggle_btn = QPushButton("💬 Send Note")
        self._note_toggle_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._note_toggle_btn.setFixedHeight(28)
        self._note_toggle_btn.setFont(QFont("Segoe UI", 8.5, QFont.Weight.Bold))
        self._note_toggle_btn.setToolTip("Send a floating comic speech bubble (8s)")
        self._note_toggle_btn.clicked.connect(self._toggle_note_composer)

        actions_grid.addWidget(self._perch_btn, 0, 0)
        actions_grid.addWidget(self._hijack_btn, 0, 1)
        actions_grid.addWidget(self._stickers_btn, 1, 0)
        actions_grid.addWidget(self._note_toggle_btn, 1, 1)
        root.addLayout(actions_grid)

        # -- Inline Note Composer (Hidden until 'Send Note' is clicked) ------
        self._note_row = QWidget(self)
        self._note_row.setStyleSheet("background: transparent;")
        note_layout = QHBoxLayout(self._note_row)
        note_layout.setContentsMargins(0, 2, 0, 0)
        note_layout.setSpacing(6)

        self._note_input = QLineEdit(self._note_row)
        self._note_input.setPlaceholderText("Write a comic note (Enter to send)...")
        self._note_input.setMaxLength(180)
        self._note_input.returnPressed.connect(self._submit_note)

        self._note_send_btn = QPushButton("Send")
        self._note_send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._note_send_btn.setFixedHeight(28)
        self._note_send_btn.setFixedWidth(54)
        self._note_send_btn.clicked.connect(self._submit_note)

        note_layout.addWidget(self._note_input, 1)
        note_layout.addWidget(self._note_send_btn)
        self._note_row.hide()
        root.addWidget(self._note_row)

        self.setFixedWidth(318)
        self.adjustSize()

    # -- Theme & State Synchronization ---------------------------------------

    def apply_role_theme(self, role: str) -> None:
        """Update glassmorphic accent styling for Deku (emerald) or Bakugo (fiery orange)."""
        self._role = role if role in ROLE_THEMES else "deku"
        theme = ROLE_THEMES[self._role]
        accent = theme["accent"]
        accent_hover = theme["accent_hover"]
        border = theme["border"]
        soft = theme["accent_soft"]

        partner_name = "Bakugo" if self._role == "deku" else "Deku"
        self._title_lbl.setText(f"{theme['emoji']} {theme['name']}  →  {partner_name}")

        sticker_label = "💚 Drop Hearts" if self._role == "deku" else "💥 Drop Sparks"
        self._stickers_btn.setText(sticker_label)
        self._stickers_btn.setToolTip(
            "Spawn fading floating hearts (Deku)"
            if self._role == "deku"
            else "Spawn fading explosion sparks (Bakugo)"
        )

        self._swap_btn.setStyleSheet(
            f"""
            QPushButton {{
                background-color: rgba(255, 255, 255, 0.08);
                color: #E2E8F0;
                border: 1px solid rgba(255, 255, 255, 0.16);
                border-radius: 7px;
                padding: 1px 8px;
                font-size: 10px;
                font-weight: 600;
            }}
            QPushButton:hover {{
                background-color: {soft};
                border-color: {border};
                color: #FFFFFF;
            }}
            """
        )

        action_qss = f"""
            QPushButton {{
                background-color: rgba(30, 41, 59, 0.84);
                color: #F1F5F9;
                border: 1px solid rgba(148, 163, 184, 0.24);
                border-radius: 8px;
                padding: 3px 8px;
            }}
            QPushButton:hover {{
                background-color: {soft};
                border-color: {border};
                color: #FFFFFF;
            }}
            QPushButton:checked {{
                background-color: {accent};
                border-color: {border};
                color: #0B1120;
            }}
        """
        for btn in (self._perch_btn, self._hijack_btn, self._stickers_btn, self._note_toggle_btn):
            btn.setStyleSheet(action_qss)

        self._note_input.setStyleSheet(
            f"""
            QLineEdit {{
                background-color: rgba(15, 23, 42, 0.92);
                color: #F8FAFC;
                border: 1px solid rgba(148, 163, 184, 0.35);
                border-radius: 8px;
                padding: 4px 8px;
                font-size: 11px;
            }}
            QLineEdit:focus {{
                border-color: {border};
            }}
            """
        )
        self._note_send_btn.setStyleSheet(
            f"""
            QPushButton {{
                background-color: {accent};
                color: #0B1120;
                border: none;
                border-radius: 8px;
                font-size: 11px;
                font-weight: 700;
            }}
            QPushButton:hover {{
                background-color: {accent_hover};
                color: #FFFFFF;
            }}
            """
        )

        self._refresh_state_button_styles()
        self.update()

    def _refresh_state_button_styles(self) -> None:
        theme = ROLE_THEMES[self._role]
        accent = theme["accent"]
        border = theme["border"]
        soft = theme["accent_soft"]

        for state_key, btn in self._state_buttons.items():
            is_active = state_key == self._current_state
            if is_active:
                btn.setStyleSheet(
                    f"""
                    QPushButton {{
                        background-color: {accent};
                        color: #0B1120;
                        border: 1px solid {border};
                        border-radius: 8px;
                        padding: 2px 4px;
                        font-weight: 700;
                    }}
                    """
                )
            else:
                btn.setStyleSheet(
                    f"""
                    QPushButton {{
                        background-color: rgba(255, 255, 255, 0.06);
                        color: #E2E8F0;
                        border: 1px solid rgba(255, 255, 255, 0.10);
                        border-radius: 8px;
                        padding: 2px 4px;
                    }}
                    QPushButton:hover {{
                        background-color: {soft};
                        border-color: {border};
                        color: #FFFFFF;
                    }}
                    """
                )

    def set_active_state(self, state: str) -> None:
        self._current_state = state.lower().strip()
        self._refresh_state_button_styles()

    def set_perch_checked(self, enabled: bool) -> None:
        self._perch_active = bool(enabled)
        self._perch_btn.blockSignals(True)
        self._perch_btn.setChecked(self._perch_active)
        self._perch_btn.blockSignals(False)

    def set_connection_status(self, status: str) -> None:
        self._status = status
        color, text = STATUS_META.get(status, ("#94A3B8", status.title()))
        self._status_dot.setStyleSheet(f"color: {color}; background: transparent;")
        self._status_dot.setToolTip(f"Firebase Sync: {text}")

    # -- Hover Show / Hide & Anchoring ---------------------------------------

    def show_above_pet(self) -> None:
        """Reveal the glassmorphic menu centered directly above the pet."""
        self._hide_timer.stop()
        self.adjustSize()
        self.reposition_above_pet()
        if not self.isVisible():
            self.show()
        self.raise_()

    def reposition_above_pet(self) -> None:
        pet_geo = self._pet.frameGeometry()
        x = pet_geo.center().x() - self.width() // 2
        y = pet_geo.top() - self.height() + 8

        screen = QApplication.screenAt(pet_geo.center()) or QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            # Flip below the pet if there isn't enough room above (e.g. perched at top of screen)
            if y < avail.top() + 6:
                y = pet_geo.bottom() - 8
            x = max(avail.left() + 8, min(x, avail.right() - self.width() - 8))
            y = max(avail.top() + 8, min(y, avail.bottom() - self.height() - 8))

        self.move(QPoint(x, y))

    def schedule_hide(self) -> None:
        """Start short grace timer before hiding so cursor can cross from pet to menu."""
        if self._note_open and self._note_input.hasFocus():
            return
        self._hide_timer.start()

    def cancel_hide(self) -> None:
        self._hide_timer.stop()

    def _hide_if_unhovered(self) -> None:
        if self._is_hovered:
            return
        if self._note_open and self._note_input.hasFocus():
            return
        # Also keep open if cursor returned back onto the pet
        if self._pet.underMouse():
            return
        self._note_row.hide()
        self._note_open = False
        self.adjustSize()
        self.hide()

    # -- Internal Slots & Events ---------------------------------------------

    def _on_state_clicked(self, state: str) -> None:
        self.state_triggered.emit(state)

    def _on_perch_toggled(self, checked: bool) -> None:
        self._perch_active = checked
        self.perch_toggled.emit(checked)

    def _toggle_note_composer(self) -> None:
        self._note_open = not self._note_open
        self._note_row.setVisible(self._note_open)
        self.adjustSize()
        self.reposition_above_pet()
        if self._note_open:
            self._hide_timer.stop()
            self.activateWindow()
            self._note_input.setFocus()

    def _submit_note(self) -> None:
        text = self._note_input.text().strip()
        if text:
            self.note_submitted.emit(text)
            self._note_input.clear()
        self._note_row.hide()
        self._note_open = False
        self.adjustSize()
        self.reposition_above_pet()

    def keyPressEvent(self, event) -> None:  # type: ignore[override]
        if event.key() == Qt.Key.Key_Escape and self._note_open:
            self._note_row.hide()
            self._note_open = False
            self.adjustSize()
            self.reposition_above_pet()
            event.accept()
            return
        super().keyPressEvent(event)

    def enterEvent(self, event) -> None:  # type: ignore[override]
        self._is_hovered = True
        self._hide_timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # type: ignore[override]
        self._is_hovered = False
        self.schedule_hide()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:  # type: ignore[override]
        """Paint sleek dark translucent glassmorphic card with role-tinted border."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(1.5, 1.5, self.width() - 3.0, self.height() - 3.0)

        # Frosted dark glass vertical gradient
        grad = QLinearGradient(0, 0, 0, self.height())
        grad.setColorAt(0.0, QColor(18, 26, 44, 232))
        grad.setColorAt(1.0, QColor(11, 17, 32, 240))

        border_color = QColor(ROLE_THEMES[self._role]["border"])
        border_color.setAlpha(145)

        painter.setBrush(QBrush(grad))
        painter.setPen(QPen(border_color, 1.5))
        painter.drawRoundedRect(rect, 15.0, 15.0)

        # Subtle inner top glass specular highlight
        highlight = QRectF(14.0, 2.5, self.width() - 28.0, 1.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(255, 255, 255, 42)))
        painter.drawRoundedRect(highlight, 0.5, 0.5)
