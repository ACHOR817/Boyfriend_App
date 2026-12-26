#!/usr/bin/env python3
"""HeroPet — Asset-Locked Mutual Two-Way Desktop Companion (Windows & macOS).

Entry point that coordinates:
- External reference-art AssetRegistry & deterministic validator (NO procedural character fallback)
- First-launch dark-mode "WHO ARE YOU?" role & Firebase setup modal
- Frameless always-on-top PetWindow with static states & stepped 2-3 frame comic interactions
- Hover-only glassmorphic HoverMenu & EffectsManager
- Two-way Firebase Realtime Database command sync (with SHA-256 local caching) + 15-min idle monitor
- System tray / macOS menu bar icon (Reset Position, Swap Role, Settings, Quit)
"""

from __future__ import annotations

import sys
from typing import Any, Dict, Optional

from PyQt6.QtCore import QPoint, QRectF, Qt
from PyQt6.QtGui import QAction, QBrush, QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from asset_registry import AssetRegistry, AssetValidationError
from config_manager import (
    AppConfig,
    ConfigManager,
    IS_MACOS,
    ROLE_THEMES,
    RoleSetupDialog,
    UI_FONT_FAMILY,
    get_app_dir,
)
from effects import EffectsManager
from firebase_sync import FirebaseSync, WindowsIdleMonitor
from hover_menu import HoverMenu
from pet_window import PetWindow


def _create_tray_icon(role: str) -> QIcon:
    """Generate a crisp 64x64 HeroPet system tray / macOS menu bar icon."""
    theme = ROLE_THEMES.get(role, ROLE_THEMES["controller"])
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    painter.setBrush(QBrush(QColor("#0F172A")))
    painter.setPen(QPen(QColor(theme["accent"]), 5.0))
    painter.drawEllipse(QRectF(5, 5, 54, 54))

    painter.setPen(QColor(theme["border"]))
    painter.setFont(QFont(UI_FONT_FAMILY, 26, QFont.Weight.ExtraBold))
    letter = "C" if role == "controller" else "P"
    painter.drawText(QRectF(0, 0, 64, 64), Qt.AlignmentFlag.AlignCenter, letter)
    painter.end()

    return QIcon(pixmap)


class HeroPetApp:
    """Main application controller wiring AssetRegistry, PetWindow, HoverMenu, Effects, Firebase, and Tray."""

    def __init__(
        self,
        qt_app: QApplication,
        config_mgr: ConfigManager,
        config: AppConfig,
        registry: AssetRegistry,
    ) -> None:
        self.qt_app = qt_app
        self.config_mgr = config_mgr
        self.config = config
        self.registry = registry

        # 1. Asset-Locked Companion Window (controller displays partner, and vice versa)
        self.pet = PetWindow(character=self.config.partner_character, registry=self.registry)
        self.pet.move_to_saved_or_default(self.config.pet_position)

        # 2. Hover-Only Glassmorphic Menu
        self.menu = HoverMenu(self.pet, role=self.config.role)
        self.menu.set_perch_checked(self.config.perch_mode)

        # 3. Effects Manager (Stickers, Comic Speech Bubble, Cursor Hijack)
        self.effects = EffectsManager(self.pet)

        # 4. Firebase Two-Way Sync + 15-Minute System Idle Monitor (Windows & macOS)
        self.firebase = FirebaseSync(self.config)
        self.idle_monitor = WindowsIdleMonitor(
            timeout_minutes=self.config.idle_timeout_minutes,
            poll_interval_ms=10_000,
        )

        # 5. System Tray / macOS Menu Bar Icon
        self._tray_menu: Optional[QMenu] = None
        self.tray = self._setup_tray()

        self.pet.register_own_hwnd(self.pet)
        self.pet.register_own_hwnd(self.menu)

        self._wire_signals()

        if self.config.perch_mode:
            self.pet.set_perch_mode(True)

        self.pet.show()
        self.firebase.start()
        self.idle_monitor.start()

    # -- System Tray / macOS Menu Bar Setup ----------------------------------

    def _setup_tray(self) -> QSystemTrayIcon:
        tray = QSystemTrayIcon(_create_tray_icon(self.config.role), self.qt_app)
        self._update_tray_tooltip(tray)

        tray_menu = QMenu()
        self._tray_menu = tray_menu

        if not IS_MACOS:
            tray_menu.setStyleSheet(
                """
                QMenu {
                    background-color: #0F172A;
                    color: #F8FAFC;
                    border: 1px solid #334155;
                    border-radius: 8px;
                    padding: 4px;
                }
                QMenu::item {
                    padding: 6px 18px;
                    border-radius: 5px;
                }
                QMenu::item:selected {
                    background-color: #1E293B;
                    color: #38BDF8;
                }
                """
            )

        reset_action = QAction("Reset Position", tray_menu)
        reset_action.triggered.connect(self.reset_position)

        swap_action = QAction("Swap Role", tray_menu)
        swap_action.triggered.connect(self.swap_role)

        settings_action = QAction("Firebase Settings...", tray_menu)
        settings_action.triggered.connect(self.open_settings_dialog)

        quit_action = QAction("Quit", tray_menu)
        quit_action.triggered.connect(self.quit_app)

        tray_menu.addAction(reset_action)
        tray_menu.addAction(swap_action)
        tray_menu.addAction(settings_action)
        tray_menu.addSeparator()
        tray_menu.addAction(quit_action)

        tray.setContextMenu(tray_menu)
        tray.activated.connect(self._on_tray_activated)
        tray.show()
        return tray

    def _update_tray_tooltip(self, tray: Optional[QSystemTrayIcon] = None) -> None:
        target = tray or self.tray
        role_name = self.config.role.title()
        partner_name = self.config.partner_character.title()
        mode = "Firebase Live" if self.config.is_firebase_configured else "Local Preview"
        target.setToolTip(f"HeroPet · You: {role_name} | Pet: {partner_name} ({mode})")

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.pet.show()
            self.pet.raise_()

    # -- Signal Wiring -------------------------------------------------------

    def _wire_signals(self) -> None:
        self.pet.hovered_in.connect(self.menu.show_above_pet)
        self.pet.hovered_out.connect(self.menu.schedule_hide)
        self.pet.moved_live.connect(self._on_pet_moved)
        self.pet.position_changed.connect(self._on_position_saved)
        self.pet.perch_mode_changed.connect(self._on_perch_changed)
        self.pet.poked.connect(self._on_pet_poked)
        self.pet.interaction_started.connect(self._on_interaction_started)
        self.pet.interaction_finished.connect(lambda _iid: self.menu.set_active_state("idle"))

        # Hover menu triggers
        self.menu.state_triggered.connect(self._on_menu_state_triggered)
        self.menu.interaction_triggered.connect(self._on_menu_interaction_triggered)
        self.menu.perch_toggled.connect(self.pet.set_perch_mode)
        self.menu.hijack_triggered.connect(self._on_menu_hijack_triggered)
        self.menu.stickers_triggered.connect(self._on_menu_stickers_triggered)
        self.menu.note_submitted.connect(self._on_menu_note_submitted)
        self.menu.swap_role_requested.connect(self.swap_role)

        # Firebase real-time incoming commands & status
        self.firebase.signal_received.connect(self._on_remote_signal)
        self.firebase.connection_status_changed.connect(self.menu.set_connection_status)

        # 15-minute inactivity monitor
        self.idle_monitor.idle_triggered.connect(self._on_user_idle)
        self.idle_monitor.activity_resumed.connect(self._on_user_resumed)

    # -- Local UI Handlers ---------------------------------------------------

    def _is_shift_held(self) -> bool:
        return bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier)

    def _should_preview_locally(self) -> bool:
        """Preview directly on own companion when offline/local or when Shift-clicking."""
        return (not self.config.is_firebase_configured) or self._is_shift_held()

    def _on_pet_moved(self, _pos: QPoint) -> None:
        if self.menu.isVisible():
            self.menu.reposition_above_pet()

    def _on_position_saved(self, x: int, y: int) -> None:
        self.config.pet_position = {"x": int(x), "y": int(y)}
        self.config_mgr.save(self.config)

    def _on_perch_changed(self, enabled: bool) -> None:
        self.menu.set_perch_checked(enabled)
        self.config.perch_mode = enabled
        self.config_mgr.save(self.config)

    def _on_pet_poked(self) -> None:
        if self.config.is_firebase_configured:
            self.firebase.send_poke()

    def _on_interaction_started(self, _interaction_id: str, sfx_cue: str) -> None:
        """Lightweight non-blocking SFX cue hook when a stepped comic interaction starts."""
        if sfx_cue:
            try:
                QApplication.beep()
            except Exception:
                pass

    def _on_menu_state_triggered(self, state: str) -> None:
        if self._should_preview_locally():
            self.pet.set_state(state)
            self.menu.set_active_state(state)
        if self.config.is_firebase_configured:
            self.firebase.send_state(state)
            self.pet.trigger_poke_bounce(strength=0.6)
            if not self._is_shift_held():
                self.effects.show_note(
                    self.config.role,
                    f"Sent '{state.replace('_', ' ').title()}' to {self.config.partner_character.title()}!",
                    duration=2.4,
                )

    def _on_menu_interaction_triggered(self, interaction_id: str) -> None:
        """Send a cross-PC stepped 2-3 frame comic command (and preview locally when offline/Shift)."""
        # Resolve target comic metadata from manifest/atlas (frames[], hold_ms[], sfx_cue, checksum)
        target_role = self.config.partner_character
        atlas_entry = (
            self.registry.atlas.get("roles", {})
            .get(target_role, {})
            .get("interactions", {})
            .get(interaction_id, {})
        )
        manifest_spec = self.registry.manifest.get("comic_interactions", {}).get(interaction_id, {})

        frames = list(atlas_entry.get("frames", []))
        hold_ms = list(atlas_entry.get("hold_ms", manifest_spec.get("hold_ms", [350, 450, 700])))
        sfx_cue = atlas_entry.get("sfx_cue") or manifest_spec.get("sfx_cue")
        checksum = atlas_entry.get("sha256") if not atlas_entry.get("is_placeholder") else None

        if self._should_preview_locally():
            self.pet.play_comic_interaction(
                interaction_id=interaction_id,
                frames=frames or None,
                hold_ms=hold_ms,
                sfx_cue=sfx_cue,
                checksum=checksum,
                settle_state=manifest_spec.get("settle_state", "idle"),
            )

        if self.config.is_firebase_configured:
            self.firebase.send_interaction(
                interaction_id=interaction_id,
                frames=frames,
                hold_ms=hold_ms,
                sfx_cue=sfx_cue,
                checksum=checksum,
            )
            if not self._is_shift_held():
                self.effects.show_note(
                    self.config.role,
                    f"Triggered '{interaction_id.replace('_', ' ').title()}' on {target_role.title()}!",
                    duration=2.4,
                )

    def _on_menu_hijack_triggered(self) -> None:
        if self._should_preview_locally():
            self.menu.hide()
            self.effects.hijack_cursor(duration=3.5)
        if self.config.is_firebase_configured:
            self.firebase.send_hijack(duration=3.5)
            if not self._is_shift_held():
                self.effects.show_note(
                    self.config.role,
                    f"Hijacking {self.config.partner_character.title()}'s cursor for 3.5s!",
                    duration=2.8,
                )

    def _on_menu_stickers_triggered(self) -> None:
        if self._should_preview_locally():
            self.effects.drop_stickers(character=self.config.role, count=14)
        else:
            self.effects.drop_stickers(character=self.config.role, count=6)
        if self.config.is_firebase_configured:
            self.firebase.send_stickers(character=self.config.role, count=14)

    def _on_menu_note_submitted(self, text: str) -> None:
        if self._should_preview_locally():
            self.effects.show_note(self.config.role, text, duration=8.0)
        if self.config.is_firebase_configured:
            self.firebase.send_note(text, duration=8.0)
            if not self._is_shift_held():
                self.effects.show_note(
                    self.config.role,
                    f"Sent note to {self.config.partner_character.title()}!",
                    duration=2.4,
                )

    # -- Incoming Firebase & Idle Handlers -----------------------------------

    def _on_remote_signal(self, payload: Dict[str, Any]) -> None:
        sig_type = str(payload.get("type", "")).lower()
        sender = str(payload.get("sender", self.config.partner_character)).lower()

        if sig_type == "interaction" or payload.get("interaction_id"):
            interaction_id = str(payload.get("interaction_id", "")).strip()
            if interaction_id:
                frames = payload.get("frames")
                hold_ms = payload.get("hold_ms")
                self.pet.play_comic_interaction(
                    interaction_id=interaction_id,
                    frames=list(frames) if isinstance(frames, list) else None,
                    hold_ms=[int(x) for x in hold_ms] if isinstance(hold_ms, list) else None,
                    sfx_cue=payload.get("sfx_cue"),
                    checksum=payload.get("checksum"),
                    remote_url=payload.get("asset_url"),
                    settle_state="idle",
                )
            return

        if sig_type == "state":
            state = str(payload.get("state", "idle")).lower()
            self.pet.set_state(state)
            self.menu.set_active_state(self.pet.state)

        elif sig_type == "hijack":
            duration = float(payload.get("duration", 3.5))
            self.effects.hijack_cursor(duration=duration)

        elif sig_type == "stickers":
            char = str(payload.get("character", sender))
            count = int(payload.get("count", 14))
            self.effects.drop_stickers(character=char, count=count)

        elif sig_type == "note":
            text = str(payload.get("text", "")).strip()
            duration = float(payload.get("duration", 8.0))
            if text:
                self.effects.show_note(sender_character=sender, text=text, duration=duration)

        elif sig_type == "poke":
            self.pet.trigger_poke_bounce(strength=1.15)

    def _on_user_idle(self) -> None:
        """After 15 minutes of inactivity, automatically set partner's companion to sleepy."""
        if self.config.is_firebase_configured:
            self.firebase.send_state("sleepy")
        else:
            self.pet.set_state("sleepy")
            self.menu.set_active_state("sleepy")

    def _on_user_resumed(self) -> None:
        """Wake partner's companion back to idle when user returns from inactivity."""
        if self.config.is_firebase_configured:
            self.firebase.send_state("idle")
        else:
            self.pet.set_state("idle")
            self.menu.set_active_state("idle")

    # -- Role Swap, Settings, Reset & Quit -----------------------------------

    def swap_role(self) -> None:
        """Toggle between Controller and Partner roles, swapping sprites, theme, and channels."""
        self.config.swap_role()
        self.config_mgr.save(self.config)

        self.pet.set_character(self.config.partner_character)
        self.menu.apply_role_theme(self.config.role)
        self.tray.setIcon(_create_tray_icon(self.config.role))
        self._update_tray_tooltip()
        self.firebase.reconfigure(self.config)

        self.effects.show_note(
            self.config.role,
            f"Swapped! You are now {self.config.role.title()} (showing {self.config.partner_character.title()}).",
            duration=3.2,
        )

    def open_settings_dialog(self) -> None:
        dialog = RoleSetupDialog(existing_config=self.config)
        if dialog.exec() and dialog.result_config is not None:
            self.config = dialog.result_config
            self.config_mgr.save(self.config)
            self.pet.set_character(self.config.partner_character)
            self.menu.apply_role_theme(self.config.role)
            self.tray.setIcon(_create_tray_icon(self.config.role))
            self._update_tray_tooltip()
            self.firebase.reconfigure(self.config)

    def reset_position(self) -> None:
        self.pet.reset_position()

    def quit_app(self) -> None:
        self.idle_monitor.stop()
        self.firebase.stop()
        self.pet.stop_background_workers()
        self.effects.cleanup()
        self.menu.hide()
        self.pet.hide()
        self.tray.hide()
        self.qt_app.quit()


def _log_fatal_error(exc: BaseException) -> None:
    """Persist unexpected startup tracebacks so windowed builds never fail silently."""
    import traceback

    tb_text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    try:
        log_path = get_app_dir() / "heropet_crash.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(tb_text, encoding="utf-8")
    except Exception:
        pass
    try:
        from PyQt6.QtWidgets import QMessageBox

        if QApplication.instance() is not None:
            QMessageBox.critical(
                None,
                "HeroPet Startup Error",
                f"HeroPet encountered an error:\n\n{exc}\n\nDetails saved to heropet_crash.log",
            )
    except Exception:
        pass


def main() -> int:
    # Optional CLI strict validation mode: `python main.py --validate-assets`
    if "--validate-assets" in sys.argv:
        try:
            AssetRegistry(strict=True).validate_all(strict=True)
            print("[HeroPet] All reference assets passed strict deterministic validation.")
            return 0
        except AssetValidationError as exc:
            print(str(exc), file=sys.stderr)
            return 1

    qt_app = QApplication(sys.argv)
    qt_app.setApplicationName("HeroPet")
    qt_app.setQuitOnLastWindowClosed(False)

    try:
        # Asset-locked registry (never draws procedural character fallback shapes)
        registry = AssetRegistry(strict=False)

        config_mgr = ConfigManager()
        config = config_mgr.load()

        if config is None:
            dialog = RoleSetupDialog()
            dialog.show()
            dialog.raise_()
            dialog.activateWindow()
            if not dialog.exec() or dialog.result_config is None:
                return 0
            config = dialog.result_config
            config_mgr.save(config)

        controller = HeroPetApp(qt_app, config_mgr, config, registry)
        controller.pet.raise_()
        qt_app._heropet_controller = controller  # type: ignore[attr-defined]
        return qt_app.exec()
    except Exception as exc:
        _log_fatal_error(exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
