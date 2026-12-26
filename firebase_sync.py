"""Two-way Firebase Realtime Database sync (REST + SSE) and Windows/macOS idle monitor."""

from __future__ import annotations

import ctypes
import json
import re
import subprocess
import sys
import threading
import time
import uuid
from typing import Any, Callable, Dict, Optional

try:
    import requests
except ImportError:  # pragma: no cover - runtime dependency listed in requirements.txt
    requests = None  # type: ignore[assignment]

from config_manager import AppConfig

# ---------------------------------------------------------------------------
# Cross-Platform System Idle Time Helpers (Windows GetLastInputInfo + macOS)
# ---------------------------------------------------------------------------


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint),
        ("dwTime", ctypes.c_uint),
    ]


_MACOS_CG_LIB: Any = None
_MACOS_CG_CHECKED: bool = False


def get_windows_idle_seconds() -> float:
    """Return seconds elapsed since the last mouse or keyboard input on Windows.

    Uses Win32 ``GetLastInputInfo`` + ``GetTickCount`` with 32-bit wraparound safety.
    Returns ``0.0`` on non-Windows platforms.
    """
    if sys.platform != "win32":
        return 0.0
    try:
        info = _LASTINPUTINFO()
        info.cbSize = ctypes.sizeof(_LASTINPUTINFO)
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        if not user32.GetLastInputInfo(ctypes.byref(info)):
            return 0.0
        tick = kernel32.GetTickCount()
        elapsed_ms = (tick - info.dwTime) & 0xFFFFFFFF
        return elapsed_ms / 1000.0
    except Exception:
        return 0.0


def get_macos_idle_seconds() -> float:
    """Return seconds elapsed since the last keyboard/mouse/trackpad input on macOS.

    Uses CoreGraphics ``CGEventSourceSecondsSinceLastEventType`` natively via ctypes,
    falling back to ``ioreg -c IOHIDSystem`` (HIDIdleTime) if unavailable.
    """
    global _MACOS_CG_LIB, _MACOS_CG_CHECKED
    if sys.platform != "darwin":
        return 0.0

    # Fast native path: CoreGraphics framework (zero subprocess overhead)
    try:
        if not _MACOS_CG_CHECKED:
            _MACOS_CG_CHECKED = True
            cg = ctypes.CDLL(
                "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics"
            )
            cg.CGEventSourceSecondsSinceLastEventType.argtypes = [
                ctypes.c_int32,
                ctypes.c_uint32,
            ]
            cg.CGEventSourceSecondsSinceLastEventType.restype = ctypes.c_double
            _MACOS_CG_LIB = cg

        if _MACOS_CG_LIB is not None:
            # kCGEventSourceStateCombinedSessionState = 0, kCGAnyInputEventType = 0xFFFFFFFF
            secs = float(_MACOS_CG_LIB.CGEventSourceSecondsSinceLastEventType(0, 0xFFFFFFFF))
            if secs >= 0.0:
                return secs
    except Exception:
        pass

    # Fallback path: ioreg HIDIdleTime (nanoseconds)
    try:
        out = subprocess.check_output(
            ["ioreg", "-c", "IOHIDSystem", "-d", "4"],
            text=True,
            timeout=1.5,
            stderr=subprocess.DEVNULL,
        )
        match = re.search(r'"HIDIdleTime"\s*=\s*(\d+)', out)
        if match:
            return int(match.group(1)) / 1_000_000_000.0
    except Exception:
        pass

    return 0.0


def get_system_idle_seconds() -> float:
    """Return OS user idle duration in seconds on Windows or macOS."""
    if sys.platform == "win32":
        return get_windows_idle_seconds()
    if sys.platform == "darwin":
        return get_macos_idle_seconds()
    return 0.0


# ---------------------------------------------------------------------------
# Qt-Integrated Firebase Sync & Idle Monitor
# ---------------------------------------------------------------------------
try:
    from PyQt6.QtCore import QObject, QTimer, pyqtSignal
except ImportError:  # Headless fallback for syntax/unit verification without PyQt6

    class QObject:  # type: ignore[no-redef]
        def __init__(self, parent: Any = None) -> None:
            pass

    class _DummySignal:
        def __init__(self, *args: Any) -> None:
            self._callbacks: list[Callable[..., Any]] = []

        def connect(self, cb: Callable[..., Any]) -> None:
            self._callbacks.append(cb)

        def emit(self, *args: Any) -> None:
            for cb in list(self._callbacks):
                cb(*args)

    def pyqtSignal(*args: Any) -> Any:  # type: ignore[no-redef]
        return _DummySignal(*args)

    QTimer = None  # type: ignore[assignment,misc]


class FirebaseSync(QObject):
    """Real-time two-way signal bridge over Firebase Realtime Database REST + SSE.

    - Deku listens to ``/signals/to_deku`` and sends to ``/signals/to_bakugo``.
    - Bakugo listens to ``/signals/to_bakugo`` and sends to ``/signals/to_deku``.
    - Automatically falls back to local/offline status when no Firebase URL is set.
    """

    signal_received = pyqtSignal(dict)
    connection_status_changed = pyqtSignal(str)  # "connected" | "connecting" | "local" | "offline" | "error"
    send_completed = pyqtSignal(bool, str)

    def __init__(self, config: AppConfig, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._config = config
        self._stop_event = threading.Event()
        self._listener_thread: Optional[threading.Thread] = None
        self._active_response: Any = None
        self._response_lock = threading.Lock()
        self._last_seen_id: Optional[str] = None
        self._connected_at: float = 0.0

    @property
    def is_configured(self) -> bool:
        return self._config.is_firebase_configured and requests is not None

    def start(self) -> None:
        """Start listening for incoming partner signals in a background daemon thread."""
        self.stop()
        if not self._config.is_firebase_configured:
            self.connection_status_changed.emit("local")
            return
        if requests is None:
            self.connection_status_changed.emit("error")
            return

        self._stop_event.clear()
        self._connected_at = time.time()
        self._listener_thread = threading.Thread(
            target=self._listen_loop,
            name="HeroPet-FirebaseSSE",
            daemon=True,
        )
        self._listener_thread.start()

    def stop(self) -> None:
        """Stop the SSE listener cleanly and close any open HTTP stream."""
        self._stop_event.set()
        with self._response_lock:
            if self._active_response is not None:
                try:
                    self._active_response.close()
                except Exception:
                    pass
                self._active_response = None
        if self._listener_thread and self._listener_thread.is_alive():
            self._listener_thread.join(timeout=1.5)
        self._listener_thread = None

    def reconfigure(self, config: AppConfig) -> None:
        """Update role/URL (e.g. after Swap Role) and reconnect immediately."""
        self._config = config
        self._last_seen_id = None
        self.start()

    # -- Outgoing Signal & Comic Command API ---------------------------------

    def send_signal(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Send a JSON command/signal payload asynchronously to the other PC's channel."""
        now_ts = time.time()
        enriched: Dict[str, Any] = {
            **payload,
            "sender": payload.get("sender") or self._config.role,
            "target": payload.get("target") or self._config.partner_character,
            "timestamp": float(payload.get("timestamp", now_ts)),
            "ts": now_ts,
            "id": str(payload.get("id") or uuid.uuid4().hex[:12]),
        }
        if not self.is_configured:
            self.send_completed.emit(False, "Local Preview Mode (no Firebase URL configured)")
            return enriched

        url = f"{self._config.firebase_url}{self._config.send_path}.json"

        def _worker() -> None:
            try:
                assert requests is not None
                resp = requests.put(url, json=enriched, timeout=8)
                resp.raise_for_status()
                label = enriched.get("interaction_id") or enriched.get("type", "signal")
                self.send_completed.emit(True, f"Sent {label} to {self._config.partner_character.title()}")
            except Exception as exc:
                self.send_completed.emit(False, f"Firebase send failed: {exc}")

        threading.Thread(target=_worker, name="HeroPet-FirebaseSend", daemon=True).start()
        return enriched

    def send_interaction(
        self,
        interaction_id: str,
        frames: list[str],
        hold_ms: list[int],
        sfx_cue: Optional[str] = None,
        checksum: Optional[str] = None,
        asset_url: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Send a lightweight stepped 2-3 frame comic interaction command to the partner PC."""
        cmd: Dict[str, Any] = {
            "type": "interaction",
            "sender": self._config.role,
            "target": self._config.partner_character,
            "interaction_id": interaction_id,
            "frames": list(frames),
            "hold_ms": [max(80, int(ms)) for ms in hold_ms],
            "sfx_cue": sfx_cue,
            "timestamp": time.time(),
        }
        if checksum:
            cmd["checksum"] = checksum
        if asset_url:
            cmd["asset_url"] = asset_url
        return self.send_signal(cmd)

    def send_state(self, state: str) -> None:
        self.send_signal({"type": "state", "state": state})

    def send_hijack(self, duration: float = 3.5) -> None:
        self.send_signal({"type": "hijack", "duration": float(duration)})

    def send_stickers(self, character: Optional[str] = None, count: int = 12) -> None:
        self.send_signal({"type": "stickers", "character": character or self._config.role, "count": int(count)})

    def send_note(self, text: str, duration: float = 8.0) -> None:
        cleaned = text.strip()
        if cleaned:
            self.send_signal({"type": "note", "text": cleaned[:220], "duration": float(duration)})

    def send_poke(self) -> None:
        self.send_signal({"type": "poke"})

    # -- Incoming SSE Listener Loop ------------------------------------------

    def _listen_loop(self) -> None:
        backoff = 2.0
        listen_url = f"{self._config.firebase_url}{self._config.listen_path}.json"
        headers = {"Accept": "text/event-stream", "Cache-Control": "no-cache"}

        while not self._stop_event.is_set():
            self.connection_status_changed.emit("connecting")
            is_initial_snapshot = True
            try:
                assert requests is not None
                with requests.get(listen_url, headers=headers, stream=True, timeout=(10, 70)) as resp:
                    with self._response_lock:
                        self._active_response = resp
                    resp.raise_for_status()
                    self.connection_status_changed.emit("connected")
                    backoff = 2.0

                    event_type = ""
                    data_lines: list[str] = []

                    for raw_line in resp.iter_lines(decode_unicode=True):
                        if self._stop_event.is_set():
                            break
                        if raw_line is None:
                            continue
                        line = raw_line.strip()

                        # Empty line marks end of an SSE frame
                        if not line:
                            if data_lines:
                                raw_data = "\n".join(data_lines)
                                self._handle_sse_event(event_type, raw_data, is_initial_snapshot)
                                if event_type in ("put", "patch"):
                                    is_initial_snapshot = False
                            event_type = ""
                            data_lines = []
                            continue

                        if line.startswith("event:"):
                            event_type = line[6:].strip()
                        elif line.startswith("data:"):
                            data_lines.append(line[5:].strip())

            except Exception:
                if not self._stop_event.is_set():
                    self.connection_status_changed.emit("offline")
            finally:
                with self._response_lock:
                    self._active_response = None

            if not self._stop_event.is_set():
                self._stop_event.wait(timeout=backoff)
                backoff = min(30.0, backoff * 1.8)

    def _handle_sse_event(self, event_type: str, raw_data: str, is_initial: bool) -> None:
        if event_type in ("keep-alive", ""):
            return
        if event_type in ("cancel", "auth_revoked"):
            self.connection_status_changed.emit("error")
            return
        if event_type not in ("put", "patch"):
            return

        try:
            envelope = json.loads(raw_data)
        except json.JSONDecodeError:
            return

        if not isinstance(envelope, dict):
            return

        payload = envelope.get("data")
        if not isinstance(payload, dict):
            return

        sig_id = str(payload.get("id") or payload.get("timestamp") or payload.get("ts") or "")
        if sig_id and sig_id == self._last_seen_id:
            return

        # On initial snapshot right after startup, skip stale events older than 12s
        # so yesterday's interaction/hijack/note doesn't fire unexpectedly on launch.
        if is_initial:
            ts = payload.get("timestamp") if payload.get("timestamp") is not None else payload.get("ts")
            if isinstance(ts, (int, float)) and (time.time() - float(ts)) > 12.0:
                self._last_seen_id = sig_id
                # Still apply persistent state mood if it was a mood state!
                if payload.get("type") == "state" and payload.get("state"):
                    self.signal_received.emit(payload)
                return

        self._last_seen_id = sig_id
        self.signal_received.emit(payload)


class WindowsIdleMonitor(QObject):
    """Monitors user inactivity on Windows (GetLastInputInfo) and macOS (CoreGraphics/ioreg).

    After ``timeout_minutes`` (default 15 min) of no keyboard/mouse input, emits
    ``idle_triggered`` so the app automatically sets the partner's pet state to ``sleepy``.
    """

    idle_triggered = pyqtSignal()
    activity_resumed = pyqtSignal()

    def __init__(
        self,
        timeout_minutes: int = 15,
        poll_interval_ms: int = 10_000,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self.timeout_seconds: float = max(60.0, float(timeout_minutes) * 60.0)
        self._is_idle: bool = False
        self._timer = QTimer(self) if QTimer is not None else None
        if self._timer is not None:
            self._timer.setInterval(poll_interval_ms)
            self._timer.timeout.connect(self.check_idle)

    def start(self) -> None:
        if self._timer is not None:
            self._timer.start()

    def stop(self) -> None:
        if self._timer is not None:
            self._timer.stop()

    def check_idle(self) -> float:
        """Check current OS idle duration and emit idle/resume transitions."""
        idle_sec = get_system_idle_seconds()
        if not self._is_idle and idle_sec >= self.timeout_seconds:
            self._is_idle = True
            self.idle_triggered.emit()
        elif self._is_idle and idle_sec < 15.0:
            self._is_idle = False
            self.activity_resumed.emit()
        return idle_sec


SystemIdleMonitor = WindowsIdleMonitor
