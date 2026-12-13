"""Frameless always-on-top PyQt6 desktop pet window with procedural micro-animations (Windows & macOS)."""

from __future__ import annotations

import ctypes
import math
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Optional, Set, Tuple

if sys.platform == "win32":
    from ctypes import wintypes
else:
    wintypes = None  # type: ignore[assignment]

from PyQt6.QtCore import QPoint, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QApplication, QMouseEvent, QMovie, QPainter, QPixmap
from PyQt6.QtWidgets import QWidget

from config_manager import IS_MACOS, get_overlay_window_flags, get_sprite_path

SPRITE_DIM = 130
CANVAS_PADDING = 16
WINDOW_DIM = SPRITE_DIM + CANVAS_PADDING * 2  # 162x162 so shake & bounce never clip

ALL_STATES: Tuple[str, ...] = (
    "idle",
    "happy",
    "angry",
    "sleepy",
    "sad",
    "jealous",
    "eating",
    "gaming",
    "trolling",
)

SHAKE_STATES: Set[str] = {"angry", "trolling"}

# ---------------------------------------------------------------------------
# Cross-Platform Foreground Window Rect Helpers (Windows + macOS Perch Mode)
# ---------------------------------------------------------------------------

_IGNORED_WIN_CLASSES = {
    "Progman",
    "WorkerW",
    "Shell_TrayWnd",
    "Shell_SecondaryTrayWnd",
    "Windows.UI.Core.CoreWindow",
    "NotifyIconOverflowWindow",
}

_IGNORED_MAC_APPS = {
    "HeroPet",
    "Python",
    "python",
    "python3",
    "Dock",
    "Window Server",
    "Control Center",
    "Notification Center",
    "Spotlight",
}

_MAC_APPLESCRIPT_BOUNDS = (
    'tell application "System Events"\n'
    "  set frontApp to first application process whose frontmost is true\n"
    "  set appName to name of frontApp\n"
    "  if (count of windows of frontApp) > 0 then\n"
    "    set wPos to position of front window of frontApp\n"
    "    set wSize to size of front window of frontApp\n"
    '    return appName & "|" & (item 1 of wPos) & "," & (item 2 of wPos) & "," & (item 1 of wSize) & "," & (item 2 of wSize)\n'
    "  end if\n"
    "end tell"
)


def _get_windows_foreground_window_rect(ignore_hwnds: Set[int]) -> Optional[Tuple[int, int, int, int]]:
    """Return (left, top, right, bottom) of the active Windows foreground window."""
    if sys.platform != "win32" or wintypes is None:
        return None
    try:
        user32 = ctypes.windll.user32
        hwnd = int(user32.GetForegroundWindow())
        if not hwnd or hwnd in ignore_hwnds:
            return None
        if user32.IsIconic(hwnd) or not user32.IsWindowVisible(hwnd):
            return None

        # Skip desktop shell / taskbar windows
        cls_buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, cls_buf, 256)
        if cls_buf.value in _IGNORED_WIN_CLASSES:
            return None

        rect = wintypes.RECT()
        DWMWA_EXTENDED_FRAME_BOUNDS = 9
        got_dwm = False
        try:
            dwmapi = ctypes.windll.dwmapi
            hr = dwmapi.DwmGetWindowAttribute(
                wintypes.HWND(hwnd),
                wintypes.DWORD(DWMWA_EXTENDED_FRAME_BOUNDS),
                ctypes.byref(rect),
                ctypes.sizeof(rect),
            )
            got_dwm = hr == 0
        except Exception:
            got_dwm = False

        if not got_dwm:
            if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return None

        width = rect.right - rect.left
        height = rect.bottom - rect.top
        if width < 160 or height < 80:
            return None
        return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))
    except Exception:
        return None


def _get_macos_foreground_window_rect() -> Optional[Tuple[int, int, int, int]]:
    """Return (left, top, right, bottom) of the active macOS frontmost window.

    Uses Quartz CGWindowListCopyWindowInfo when PyObjC Quartz is installed, and
    falls back cleanly to AppleScript (System Events) with zero extra packages.
    """
    if sys.platform != "darwin":
        return None

    own_pid = os.getpid()

    # Fast native path if pyobjc-framework-Quartz is available
    try:
        import Quartz  # type: ignore[import-not-found]

        options = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
        win_list = Quartz.CGWindowListCopyWindowInfo(options, Quartz.kCGNullWindowID) or []
        for win in win_list:
            if int(win.get("kCGWindowLayer", -1)) != 0:
                continue
            if int(win.get("kCGWindowOwnerPID", -1)) == own_pid:
                continue
            owner = str(win.get("kCGWindowOwnerName", ""))
            if owner in _IGNORED_MAC_APPS:
                continue
            bounds = win.get("kCGWindowBounds") or {}
            x = int(bounds.get("X", 0))
            y = int(bounds.get("Y", 0))
            w = int(bounds.get("Width", 0))
            h = int(bounds.get("Height", 0))
            if w >= 160 and h >= 80:
                return (x, y, x + w, y + h)
    except Exception:
        pass

    # Zero-dependency fallback via osascript (System Events)
    try:
        out = subprocess.check_output(
            ["osascript", "-e", _MAC_APPLESCRIPT_BOUNDS],
            text=True,
            timeout=0.5,
            stderr=subprocess.DEVNULL,
        ).strip()
        if "|" not in out:
            return None
        app_name, coords_str = out.split("|", 1)
        if app_name.strip() in _IGNORED_MAC_APPS:
            return None
        x, y, w, h = [int(float(v.strip())) for v in coords_str.split(",")]
        if w < 160 or h < 80:
            return None
        return (x, y, x + w, y + h)
    except Exception:
        return None


def get_foreground_window_rect(ignore_hwnds: Set[int]) -> Optional[Tuple[int, int, int, int]]:
    """Return (left, top, right, bottom) of the active foreground window on Windows or macOS."""
    if sys.platform == "win32":
        return _get_windows_foreground_window_rect(ignore_hwnds)
    if sys.platform == "darwin":
        return _get_macos_foreground_window_rect()
    return None


class PetWindow(QWidget):
    """Transparent, frameless, always-on-top desktop pet rendered with QMovie + procedural FX."""

    hovered_in = pyqtSignal()
    hovered_out = pyqtSignal()
    poked = pyqtSignal()
    position_changed = pyqtSignal(int, int)
    moved_live = pyqtSignal(QPoint)
    state_changed = pyqtSignal(str)
    perch_mode_changed = pyqtSignal(bool)

    def __init__(self, character: str = "bakugo", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._character: str = character
        self._state: str = "idle"
        self._movie: Optional[QMovie] = None
        self._perch_mode: bool = False
        self._perch_x_ratio: float = 0.72  # Preferred perch position along active window top edge
        self._hijack_active: bool = False
        self._ignore_hwnds: Set[int] = set()
        self._mac_perch_rect: Optional[Tuple[int, int, int, int]] = None
        self._mac_perch_stop = threading.Event()
        self._mac_perch_thread: Optional[threading.Thread] = None

        # Drag state
        self._dragging: bool = False
        self._drag_offset = QPoint()
        self._press_global = QPoint()
        self._moved_during_press: bool = False

        # Procedural micro-animation clock & spring bounce state
        self._start_time: float = time.perf_counter()
        self._poke_time: float = -10.0  # Timestamp of last click/poke bounce
        self._poke_strength: float = 1.0

        # Window setup: cross-platform frameless, transparent, always on top
        self.setWindowTitle("HeroPet")
        self.setWindowFlags(get_overlay_window_flags(click_through=False))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setMouseTracking(True)
        self.setFixedSize(WINDOW_DIM, WINDOW_DIM)

        # Optional auto-revert timer for transient burst reactions
        self._revert_timer = QTimer(self)
        self._revert_timer.setSingleShot(True)
        self._revert_timer.timeout.connect(lambda: self.set_state("idle"))

        # 60 FPS procedural animation loop (bobbing, squash/stretch, shake)
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(16)
        self._anim_timer.timeout.connect(self._on_anim_tick)
        self._anim_timer.start()

        # Window Perch Mode tracking timer (~30 FPS smooth lerp)
        self._perch_timer = QTimer(self)
        self._perch_timer.setInterval(33)
        self._perch_timer.timeout.connect(self._update_perch_position)

        self.load_sprite(self._character, self._state)

    # -- Public Properties & Controls ----------------------------------------

    @property
    def character(self) -> str:
        return self._character

    @property
    def state(self) -> str:
        return self._state

    @property
    def perch_mode(self) -> bool:
        return self._perch_mode

    def register_own_hwnd(self, widget: QWidget) -> None:
        """Register another HeroPet window so Perch Mode never tries to perch on our own UI."""
        try:
            hwnd = int(widget.winId())
            if hwnd:
                self._ignore_hwnds.add(hwnd)
        except Exception:
            pass

    def set_hijack_active(self, active: bool) -> None:
        """Pause perch snapping while cursor hijack controls pet movement."""
        self._hijack_active = active

    def set_character(self, character: str) -> None:
        """Switch displayed character ('deku' or 'bakugo') and reload current state sprite."""
        if character == self._character:
            return
        self._character = character
        self.load_sprite(self._character, self._state)
        self.trigger_poke_bounce(strength=0.75)

    def set_state(self, state: str, revert_after_seconds: Optional[float] = None) -> None:
        """Switch displayed animation state (one of the 9 HeroPet states)."""
        normalized = state.lower().strip()
        if normalized not in ALL_STATES:
            normalized = "idle"

        self._revert_timer.stop()
        changed = normalized != self._state
        self._state = normalized
        self.load_sprite(self._character, self._state)
        self.trigger_poke_bounce(strength=0.65)

        if revert_after_seconds and revert_after_seconds > 0 and normalized != "idle":
            self._revert_timer.start(int(revert_after_seconds * 1000))

        if changed:
            self.state_changed.emit(self._state)

    def load_sprite(self, character: str, state: str) -> None:
        """Load transparent GIF into QMovie at 130x130px with smooth scaling."""
        gif_path: Path = get_sprite_path(character, state)
        if not gif_path.exists():
            gif_path = get_sprite_path(character, "idle")

        if self._movie is not None:
            self._movie.stop()
            self._movie.deleteLater()
            self._movie = None

        if not gif_path.exists():
            self.update()
            return

        movie = QMovie(str(gif_path), parent=self)
        movie.setCacheMode(QMovie.CacheMode.CacheAll)
        movie.frameChanged.connect(self.update)
        movie.start()
        self._movie = movie
        self.update()

    def trigger_poke_bounce(self, strength: float = 1.0) -> None:
        """Trigger a lively squash-and-stretch spring bounce."""
        self._poke_time = time.perf_counter()
        self._poke_strength = max(0.25, min(1.5, strength))

    def set_perch_mode(self, enabled: bool) -> None:
        """Toggle Window Perch Mode (snaps pet onto top edge of active foreground window)."""
        enabled = bool(enabled)
        if self._perch_mode == enabled:
            return
        self._perch_mode = enabled
        if enabled:
            self.register_own_hwnd(self)
            if IS_MACOS:
                self._start_mac_perch_poller()
            self._perch_timer.start()
            self._update_perch_position()
        else:
            self._perch_timer.stop()
            if IS_MACOS:
                self._stop_mac_perch_poller()
        self.perch_mode_changed.emit(self._perch_mode)

    def _start_mac_perch_poller(self) -> None:
        self._stop_mac_perch_poller()
        self._mac_perch_stop.clear()
        self._mac_perch_thread = threading.Thread(
            target=self._mac_perch_loop,
            name="HeroPet-MacPerch",
            daemon=True,
        )
        self._mac_perch_thread.start()

    def _stop_mac_perch_poller(self) -> None:
        self._mac_perch_stop.set()
        self._mac_perch_thread = None

    def _mac_perch_loop(self) -> None:
        while not self._mac_perch_stop.is_set():
            rect = _get_macos_foreground_window_rect()
            if rect is not None:
                self._mac_perch_rect = rect
            self._mac_perch_stop.wait(timeout=0.28)

    def stop_background_workers(self) -> None:
        """Cleanly stop any background polling threads on app exit."""
        self._perch_timer.stop()
        self._stop_mac_perch_poller()

    def reset_position(self) -> None:
        """Disable Perch Mode and move pet to a cozy bottom-right corner on the primary monitor."""
        if self._perch_mode:
            self.set_perch_mode(False)
        screen = QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            x = avail.right() - self.width() - 36
            y = avail.bottom() - self.height() - 18
        else:
            x, y = 200, 200
        self.move(x, y)
        self.moved_live.emit(self.pos())
        self.position_changed.emit(x, y)

    def move_to_saved_or_default(self, saved_pos: Optional[dict]) -> None:
        """Restore pet position from config if still on a visible screen, else reset."""
        if isinstance(saved_pos, dict) and "x" in saved_pos and "y" in saved_pos:
            x, y = int(saved_pos["x"]), int(saved_pos["y"])
            target = QPoint(x + self.width() // 2, y + self.height() // 2)
            # Verify point lies on at least one active monitor
            for scr in QApplication.screens():
                if scr.availableGeometry().contains(target):
                    self.move(x, y)
                    self.moved_live.emit(self.pos())
                    return
        self.reset_position()

    def sprite_center_global(self) -> QPoint:
        """Return global screen coordinates of the center of the rendered pet sprite."""
        return self.mapToGlobal(QPoint(self.width() // 2, self.height() // 2))

    # -- Procedural Animation & Rendering ------------------------------------

    def _on_anim_tick(self) -> None:
        self.update()

    def _compute_procedural_transform(self) -> Tuple[float, float, float, float]:
        """Compute (offset_x, offset_y, scale_x, scale_y) for lively micro-animations."""
        now = time.perf_counter()
        t = now - self._start_time

        # 1. Gentle sine-wave idle breathing & vertical bobbing
        if self._state == "sleepy":
            bob_y = math.sin(t * 1.35) * 1.6
            breath_sy = 1.0 + math.sin(t * 1.35) * 0.032
            breath_sx = 1.0 - math.sin(t * 1.35) * 0.020
        elif self._state == "happy":
            bob_y = -abs(math.sin(t * 4.2)) * 4.0
            breath_sy = 1.0 + math.sin(t * 4.2) * 0.030
            breath_sx = 1.0 - math.sin(t * 4.2) * 0.020
        else:
            bob_y = math.sin(t * 2.5) * 2.5
            breath_sy = 1.0 + math.sin(t * 2.5) * 0.024
            breath_sx = 1.0 - math.sin(t * 2.5) * 0.015

        offset_x = 0.0
        offset_y = bob_y
        scale_x = breath_sx
        scale_y = breath_sy

        # 2. Smooth squash-and-stretch spring bounce on click/poke
        dt_poke = now - self._poke_time
        if 0.0 <= dt_poke < 0.72:
            decay = math.exp(-6.2 * dt_poke)
            wave = math.cos(21.0 * dt_poke)
            # Initial frame squashes wide & short, then rebounds tall & narrow
            squash = 0.19 * self._poke_strength * decay * wave
            scale_x *= 1.0 + squash
            scale_y *= max(0.72, 1.0 - squash * 1.08)
            # Cute upward hop right after the initial squash
            hop = math.sin(min(math.pi, dt_poke * 8.5)) * 7.5 * self._poke_strength * decay
            offset_y -= hop

        # 3. ±4px energetic shake for angry & trolling states
        if self._state in SHAKE_STATES:
            offset_x += math.sin(t * 54.0) * 4.0
            offset_y += math.cos(t * 43.0) * 1.8

        return offset_x, offset_y, scale_x, scale_y

    def paintEvent(self, event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        if self._movie is None:
            return

        raw_pixmap: QPixmap = self._movie.currentPixmap()
        if raw_pixmap.isNull():
            return

        # HiDPI-aware smooth 130x130px scaling
        dpr = max(1.0, float(self.devicePixelRatioF()))
        target_px = int(round(SPRITE_DIM * dpr))
        scaled = raw_pixmap.scaled(
            QSize(target_px, target_px),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        scaled.setDevicePixelRatio(dpr)

        dx, dy, sx, sy = self._compute_procedural_transform()

        # Pivot at bottom-center of the 130x130 sprite so squash/stretch stays grounded
        pivot_x = self.width() / 2.0 + dx
        pivot_y = CANVAS_PADDING + SPRITE_DIM + dy

        painter.save()
        painter.translate(pivot_x, pivot_y)
        painter.scale(sx, sy)

        draw_w = scaled.width() / dpr
        draw_h = scaled.height() / dpr
        dest = QRectF(-draw_w / 2.0, -draw_h, draw_w, draw_h)
        painter.drawPixmap(dest, scaled, QRectF(scaled.rect()))
        painter.restore()

    # -- Window Perch Mode Logic ---------------------------------------------

    def _update_perch_position(self) -> None:
        if not self._perch_mode or self._dragging or self._hijack_active:
            return

        if IS_MACOS:
            rect = self._mac_perch_rect
        else:
            self.register_own_hwnd(self)
            rect = get_foreground_window_rect(self._ignore_hwnds)
        if rect is None:
            return

        left, top, right, _bottom = rect
        win_w = right - left

        # Position feet right along the top border of the active window
        feet_offset_from_window_top = CANVAS_PADDING + SPRITE_DIM - 8
        target_x = int(left + win_w * self._perch_x_ratio - self.width() / 2)
        target_y = int(top - feet_offset_from_window_top)

        # Clamp within the active monitor so the pet stays visible even on maximized windows
        screen = QApplication.screenAt(QPoint((left + right) // 2, max(0, top + 20))) or QApplication.primaryScreen()
        if screen is not None:
            geom = screen.availableGeometry()
            target_x = max(geom.left(), min(target_x, geom.right() - self.width()))
            # If the window is maximized at the very top, perch cleanly along the titlebar edge
            min_y = geom.top() - CANVAS_PADDING + 2
            target_y = max(min_y, min(target_y, geom.bottom() - self.height()))

        # Smooth exponential glide toward perch target
        curr = self.pos()
        nx = curr.x() + (target_x - curr.x()) * 0.28
        ny = curr.y() + (target_y - curr.y()) * 0.28
        if abs(target_x - curr.x()) <= 1.5:
            nx = float(target_x)
        if abs(target_y - curr.y()) <= 1.5:
            ny = float(target_y)

        new_pt = QPoint(int(round(nx)), int(round(ny)))
        if new_pt != curr:
            self.move(new_pt)
            self.moved_live.emit(new_pt)

    # -- Mouse & Hover Events ------------------------------------------------

    def enterEvent(self, event) -> None:  # type: ignore[override]
        self.hovered_in.emit()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # type: ignore[override]
        self.hovered_out.emit()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._moved_during_press = False
            self._press_global = event.globalPosition().toPoint()
            self._drag_offset = self._press_global - self.frameGeometry().topLeft()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if self._dragging and (event.buttons() & Qt.MouseButton.LeftButton):
            global_pos = event.globalPosition().toPoint()
            if (global_pos - self._press_global).manhattanLength() > 5:
                self._moved_during_press = True
                if self._perch_mode:
                    # Detach from perch when the user drags the pet manually
                    self.set_perch_mode(False)
            new_top_left = global_pos - self._drag_offset
            self.move(new_top_left)
            self.moved_live.emit(new_top_left)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            self.setCursor(Qt.CursorShape.ArrowCursor)
            if not self._moved_during_press:
                self.trigger_poke_bounce(strength=1.0)
                self.poked.emit()
            else:
                self.position_changed.emit(self.x(), self.y())
            event.accept()
            return
        super().mouseReleaseEvent(event)
