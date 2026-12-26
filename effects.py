"""Visual effects & harassment mechanics: floating stickers, comic speech bubbles, and cursor hijack."""

from __future__ import annotations

import ctypes
import math
import random
import sys
import time
from typing import List, Optional, TYPE_CHECKING

from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, pyqtSignal, QObject
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)
from PyQt6.QtWidgets import QApplication, QWidget

from config_manager import UI_FONT_FAMILY, get_overlay_window_flags

if TYPE_CHECKING:
    from pet_window import PetWindow


class _CGPoint(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


_MACOS_CG_CURSOR: object = None
_MACOS_CG_CURSOR_CHECKED: bool = False


def _set_cursor_pos(x: int, y: int) -> None:
    """Move the mouse cursor safely on Windows (SetCursorPos) and macOS (CoreGraphics/Qt)."""
    global _MACOS_CG_CURSOR, _MACOS_CG_CURSOR_CHECKED
    if sys.platform == "win32":
        try:
            ctypes.windll.user32.SetCursorPos(int(x), int(y))
            return
        except Exception:
            pass
    elif sys.platform == "darwin":
        try:
            if not _MACOS_CG_CURSOR_CHECKED:
                _MACOS_CG_CURSOR_CHECKED = True
                cg = ctypes.CDLL(
                    "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
                )
                cg.CGWarpMouseCursorPosition.argtypes = [_CGPoint]
                cg.CGWarpMouseCursorPosition.restype = ctypes.c_int32
                cg.CGAssociateMouseAndMouseCursorPosition.argtypes = [ctypes.c_uint32]
                cg.CGAssociateMouseAndMouseCursorPosition.restype = ctypes.c_int32
                _MACOS_CG_CURSOR = cg
            if _MACOS_CG_CURSOR is not None:
                _MACOS_CG_CURSOR.CGWarpMouseCursorPosition(_CGPoint(float(x), float(y)))  # type: ignore[attr-defined]
                _MACOS_CG_CURSOR.CGAssociateMouseAndMouseCursorPosition(1)  # type: ignore[attr-defined]
                return
        except Exception:
            pass
    QCursor.setPos(int(x), int(y))


# ---------------------------------------------------------------------------
# 1. Floating Stickers (Hearts for Deku, Explosion Sparks for Bakugo)
# ---------------------------------------------------------------------------


class FloatingSticker(QWidget):
    """Click-through translucent animated particle widget (hearts or explosion sparks)."""

    finished = pyqtSignal(object)

    def __init__(
        self,
        kind: str,  # "heart" (Deku) or "explosion" (Bakugo)
        origin: QPoint,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._kind = kind
        self._start = time.perf_counter()

        self.setWindowFlags(get_overlay_window_flags(click_through=True))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        if kind == "heart":
            self._size = random.randint(28, 44)
            self._duration = random.uniform(1.8, 2.5)
            self._x = float(origin.x() + random.randint(-46, 46))
            self._y = float(origin.y() + random.randint(-28, 12))
            self._vx = random.uniform(-16.0, 16.0)
            self._vy = random.uniform(-82.0, -52.0)
            self._sway_amp = random.uniform(14.0, 28.0)
            self._sway_freq = random.uniform(2.5, 4.2)
            self._phase = random.uniform(0.0, math.tau)
            self._color = random.choice(
                [
                    QColor("#34D399"),  # Emerald heart
                    QColor("#10B981"),  # Hero green
                    QColor("#F472B6"),  # Sweet pink
                    QColor("#FB7185"),  # Rose coral
                ]
            )
            self._rotation = random.uniform(-14.0, 14.0)
            self._rot_speed = random.uniform(-22.0, 22.0)
        else:
            # Bakugo explosive starburst sparks
            self._size = random.randint(30, 50)
            self._duration = random.uniform(1.1, 1.75)
            angle = random.uniform(0.0, math.tau)
            speed = random.uniform(85.0, 195.0)
            self._x = float(origin.x() + random.randint(-22, 22))
            self._y = float(origin.y() + random.randint(-22, 22))
            self._vx = math.cos(angle) * speed
            self._vy = math.sin(angle) * speed - 45.0
            self._sway_amp = 0.0
            self._sway_freq = 0.0
            self._phase = random.uniform(0.0, math.tau)
            self._color = random.choice(
                [
                    QColor("#F97316"),  # Fiery orange
                    QColor("#EF4444"),  # Blast crimson
                    QColor("#FACC15"),  # Bright spark yellow
                    QColor("#FB923C"),  # Amber glow
                ]
            )
            self._rotation = random.uniform(0.0, 360.0)
            self._rot_speed = random.uniform(-240.0, 240.0)

        self._last_tick = self._start
        self._progress = 0.0
        self.setFixedSize(self._size + 12, self._size + 12)
        self.move(int(self._x - self.width() / 2), int(self._y - self.height() / 2))

        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self.show()

    def _tick(self) -> None:
        now = time.perf_counter()
        dt = min(0.05, now - self._last_tick)
        self._last_tick = now
        elapsed = now - self._start
        self._progress = min(1.0, elapsed / self._duration)

        if self._progress >= 1.0:
            self._timer.stop()
            self.hide()
            self.finished.emit(self)
            self.deleteLater()
            return

        if self._kind == "heart":
            self._x += self._vx * dt + math.cos(elapsed * self._sway_freq + self._phase) * self._sway_amp * dt
            self._y += self._vy * dt
            self._rotation += self._rot_speed * dt
        else:
            # Radial burst with drag and gentle gravity
            drag = math.pow(0.28, dt)
            self._vx *= drag
            self._vy = self._vy * drag + 165.0 * dt
            self._x += self._vx * dt
            self._y += self._vy * dt
            self._rotation += self._rot_speed * dt

        self.move(int(self._x - self.width() / 2), int(self._y - self.height() / 2))
        self.update()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Pop-in during first 15%, smooth fade-out during last 45%
        if self._progress < 0.15:
            scale = 0.35 + 0.65 * (self._progress / 0.15)
            alpha = min(1.0, self._progress / 0.12)
        else:
            fade_t = max(0.0, (self._progress - 0.55) / 0.45)
            alpha = max(0.0, 1.0 - fade_t * fade_t)
            scale = 1.0 + (0.18 if self._kind == "explosion" else 0.08) * self._progress

        painter.setOpacity(alpha)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        painter.translate(cx, cy)
        painter.rotate(self._rotation)
        painter.scale(scale, scale)

        r = self._size * 0.42
        if self._kind == "heart":
            self._paint_heart(painter, r)
        else:
            self._paint_explosion(painter, r)

    def _paint_heart(self, painter: QPainter, r: float) -> None:
        path = QPainterPath()
        path.moveTo(0.0, r * 0.85)
        path.cubicTo(-r * 1.35, r * 0.15, -r * 1.15, -r * 0.95, 0.0, -r * 0.25)
        path.cubicTo(r * 1.15, -r * 0.95, r * 1.35, r * 0.15, 0.0, r * 0.85)

        painter.setPen(QPen(QColor(20, 24, 32, 200), 1.8))
        painter.setBrush(QBrush(self._color))
        painter.drawPath(path)

        # Cute glossy catchlight
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(255, 255, 255, 175)))
        painter.drawEllipse(QPointF(-r * 0.42, -r * 0.28), r * 0.19, r * 0.13)

    def _paint_explosion(self, painter: QPainter, r: float) -> None:
        # Outer jagged comic explosion starburst
        points = 9
        outer_poly = QPolygonF()
        for i in range(points * 2):
            ang = i * math.pi / points
            rad = r * (1.15 if i % 2 == 0 else 0.48)
            outer_poly.append(QPointF(math.cos(ang) * rad, math.sin(ang) * rad))

        painter.setPen(QPen(QColor(24, 18, 22, 220), 1.8))
        painter.setBrush(QBrush(self._color))
        painter.drawPolygon(outer_poly)

        # Bright yellow-white hot core
        inner_poly = QPolygonF()
        for i in range(points * 2):
            ang = (i * math.pi / points) + 0.18
            rad = r * (0.62 if i % 2 == 0 else 0.26)
            inner_poly.append(QPointF(math.cos(ang) * rad, math.sin(ang) * rad))

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor("#FEF08A")))
        painter.drawPolygon(inner_poly)


# ---------------------------------------------------------------------------
# 2. Floating Comic Speech Bubble (8-second partner note)
# ---------------------------------------------------------------------------


class SpeechBubble(QWidget):
    """Floating comic-book speech bubble anchored above the pet for 8 seconds."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._text: str = ""
        self._sender_label: str = "HERO SAYS"
        self._accent = QColor("#10B981")
        self._opacity: float = 0.0
        self._show_started: float = 0.0
        self._duration: float = 8.0
        self._tail_height: int = 13

        self.setWindowFlags(get_overlay_window_flags(click_through=True))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._header_font = QFont(UI_FONT_FAMILY, 8, QFont.Weight.ExtraBold)
        self._body_font = QFont(UI_FONT_FAMILY, 10, QFont.Weight.DemiBold)

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(20)
        self._anim_timer.timeout.connect(self._on_tick)

    def show_message(
        self,
        sender_character: str,
        text: str,
        pet_window: "PetWindow",
        duration: float = 8.0,
    ) -> None:
        """Display a comic speech bubble above the pet for `duration` seconds (default 8s)."""
        self._text = text.strip()
        if not self._text:
            return

        is_partner = sender_character.lower() in ("partner", "deku")
        self._sender_label = "⚡ PARTNER SAYS" if is_partner else "💥 CONTROLLER SAYS"
        self._accent = QColor("#10B981") if is_partner else QColor("#F97316")
        self._duration = max(1.5, float(duration))
        self._show_started = time.perf_counter()

        # Measure wrapped text to size the speech bubble neatly
        fm = QFontMetrics(self._body_font)
        max_text_w = 220
        bound = fm.boundingRect(0, 0, max_text_w, 400, Qt.TextFlag.TextWordWrap, self._text)
        bubble_w = max(145, min(256, bound.width() + 34))
        bubble_h = max(62, bound.height() + 44)
        self.setFixedSize(bubble_w + 8, bubble_h + self._tail_height + 8)

        self.reposition_for_pet(pet_window)
        self.show()
        self.raise_()
        self._anim_timer.start()
        self.update()

    def reposition_for_pet(self, pet_window: "PetWindow") -> None:
        """Anchor bubble centered right above the pet, clamped to the current monitor."""
        if not self._text:
            return
        pet_geo = pet_window.frameGeometry()
        target_x = pet_geo.center().x() - self.width() // 2
        target_y = pet_geo.top() - self.height() + 14

        screen = QApplication.screenAt(pet_geo.center()) or QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            target_x = max(avail.left() + 8, min(target_x, avail.right() - self.width() - 8))
            target_y = max(avail.top() + 8, min(target_y, avail.bottom() - self.height() - 8))

        self.move(target_x, target_y)

    def _on_tick(self) -> None:
        elapsed = time.perf_counter() - self._show_started
        if elapsed >= self._duration:
            self._anim_timer.stop()
            self.hide()
            return

        if elapsed < 0.20:
            self._opacity = elapsed / 0.20
        elif elapsed > self._duration - 0.50:
            self._opacity = max(0.0, (self._duration - elapsed) / 0.50)
        else:
            self._opacity = 1.0
        self.update()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setOpacity(self._opacity)

        margin = 4
        box_w = self.width() - margin * 2
        box_h = self.height() - margin * 2 - self._tail_height
        rect = QRectF(margin, margin, box_w, box_h)

        # Comic speech bubble body + crisp downward pointer tail
        tail_cx = rect.center().x()
        tail_tip_y = rect.bottom() + self._tail_height

        path = QPainterPath()
        path.addRoundedRect(rect, 14, 14)

        tail = QPainterPath()
        tail.moveTo(tail_cx - 10, rect.bottom() - 1)
        tail.lineTo(tail_cx, tail_tip_y)
        tail.lineTo(tail_cx + 10, rect.bottom() - 1)
        tail.closeSubpath()
        bubble_path = path.united(tail)

        # Offset comic ink shadow
        painter.save()
        painter.translate(2.5, 3.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(15, 23, 42, 110)))
        painter.drawPath(bubble_path)
        painter.restore()

        # Crisp off-white manga speech panel with bold ink border
        painter.setPen(QPen(QColor("#0F172A"), 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(QBrush(QColor("#FFFDF7")))
        painter.drawPath(bubble_path)

        # Character-accented header badge
        header_rect = QRectF(rect.left() + 12, rect.top() + 8, rect.width() - 24, 16)
        painter.setFont(self._header_font)
        painter.setPen(self._accent)
        painter.drawText(header_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._sender_label)

        # Wrapped note body
        body_rect = QRectF(rect.left() + 12, rect.top() + 26, rect.width() - 24, rect.height() - 34)
        painter.setFont(self._body_font)
        painter.setPen(QColor("#0F172A"))
        painter.drawText(
            body_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap,
            self._text,
        )


# ---------------------------------------------------------------------------
# 3. Cursor Hijack Controller (3.5s playful nudge)
# ---------------------------------------------------------------------------


class CursorHijackController(QObject):
    """Moves the pet to the user's mouse cursor and gently nudges it for 3.5 seconds."""

    hijack_started = pyqtSignal()
    hijack_finished = pyqtSignal()

    def __init__(self, pet_window: "PetWindow", parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._pet = pet_window
        self._active = False
        self._start_time = 0.0
        self._duration = 3.5
        self._prev_state = "idle"
        self._phase = 0.0

        self._timer = QTimer(self)
        self._timer.setInterval(16)  # 60 FPS smooth chase & nudge
        self._timer.timeout.connect(self._tick)

    @property
    def is_active(self) -> bool:
        return self._active

    def start(self, duration: float = 3.5) -> None:
        self._duration = max(0.5, float(duration))
        self._start_time = time.perf_counter()
        self._phase = random.uniform(0.0, math.tau)
        if not self._active:
            self._prev_state = self._pet.state
            self._active = True
            self._pet.set_hijack_active(True)
            self._pet.set_state("pout")
            self.hijack_started.emit()
        self._timer.start()

    def stop(self) -> None:
        if not self._active:
            return
        self._timer.stop()
        self._active = False
        self._pet.set_hijack_active(False)
        self._pet.set_state(self._prev_state)
        self._pet.trigger_poke_bounce(strength=0.9)
        self.hijack_finished.emit()

    def _tick(self) -> None:
        elapsed = time.perf_counter() - self._start_time
        if elapsed >= self._duration:
            self.stop()
            return

        cursor = QCursor.pos()
        pet_center = self._pet.sprite_center_global()
        dx = cursor.x() - pet_center.x()
        dy = cursor.y() - pet_center.y()
        dist = math.hypot(dx, dy)

        # Glide pet toward the cursor (slightly offset so pet sits playfully beside the pointer)
        target_x = cursor.x() - self._pet.width() // 2 + 18
        target_y = cursor.y() - self._pet.height() // 2 + 12
        curr = self._pet.pos()
        nx = curr.x() + (target_x - curr.x()) * 0.24
        ny = curr.y() + (target_y - curr.y()) * 0.24
        new_pos = QPoint(int(round(nx)), int(round(ny)))
        self._pet.move(new_pos)
        self._pet.moved_live.emit(new_pos)

        # Once close to the cursor, gently nudge it in a playful mischievous wobble
        if dist < 95.0:
            nudge_x = int(round(math.cos(elapsed * 7.5 + self._phase) * 3.8))
            nudge_y = int(round(math.sin(elapsed * 5.2 + self._phase) * 3.2))
            next_cx = cursor.x() + nudge_x
            next_cy = cursor.y() + nudge_y

            # Keep cursor inside visible screen boundaries
            screen = QApplication.screenAt(cursor) or QApplication.primaryScreen()
            if screen is not None:
                geom = screen.geometry()
                next_cx = max(geom.left() + 10, min(next_cx, geom.right() - 10))
                next_cy = max(geom.top() + 10, min(next_cy, geom.bottom() - 10))

            _set_cursor_pos(next_cx, next_cy)


# ---------------------------------------------------------------------------
# 4. Unified Effects Manager
# ---------------------------------------------------------------------------


class EffectsManager(QObject):
    """Coordinates stickers, floating comic speech bubbles, and cursor hijack."""

    def __init__(self, pet_window: "PetWindow", parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._pet = pet_window
        self._stickers: List[FloatingSticker] = []
        self._bubble = SpeechBubble()
        self._hijack = CursorHijackController(pet_window, self)

        self._pet.moved_live.connect(self._on_pet_moved)

    def drop_stickers(
        self,
        character: str,
        origin: Optional[QPoint] = None,
        count: int = 12,
    ) -> None:
        """Spawn floating hearts (partner) or explosion sparks (controller) around the pet."""
        kind = "heart" if character.lower() in ("partner", "deku") else "explosion"
        center = origin if origin is not None else self._pet.sprite_center_global()
        clamped_count = max(3, min(24, int(count)))

        # Stagger spawns slightly over ~220ms for an organic lively burst
        for i in range(clamped_count):
            delay_ms = i * (22 if kind == "heart" else 14)
            QTimer.singleShot(delay_ms, lambda k=kind, c=QPoint(center): self._spawn_one(k, c))

    def _spawn_one(self, kind: str, center: QPoint) -> None:
        sticker = FloatingSticker(kind, center)
        sticker.finished.connect(self._remove_sticker)
        self._stickers.append(sticker)

    def _remove_sticker(self, sticker: object) -> None:
        try:
            self._stickers.remove(sticker)  # type: ignore[arg-type]
        except ValueError:
            pass

    def show_note(self, sender_character: str, text: str, duration: float = 8.0) -> None:
        """Show a floating comic speech bubble above the pet for 8 seconds."""
        self._bubble.show_message(sender_character, text, self._pet, duration=duration)

    def hijack_cursor(self, duration: float = 3.5) -> None:
        """Run the 3.5s cursor hijack sequence."""
        self._hijack.start(duration=duration)

    def _on_pet_moved(self, _pos: QPoint) -> None:
        if self._bubble.isVisible():
            self._bubble.reposition_for_pet(self._pet)

    def cleanup(self) -> None:
        """Stop all active animations and close overlay widgets cleanly."""
        self._hijack.stop()
        self._bubble.hide()
        for sticker in list(self._stickers):
            sticker.hide()
            sticker.deleteLater()
        self._stickers.clear()
