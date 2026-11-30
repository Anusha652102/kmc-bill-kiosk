"""Camera presence detection: notice a customer walking up to the kiosk.

Runs on the kiosk PC, fully offline, using OpenCV's built-in face detector
(Haar cascade).  A face must be seen in several frames in a row and be large
enough (= the person is standing close, not walking past far away) before we
say "a customer has arrived".  Nothing is recorded or saved — each frame is
looked at and thrown away.

If OpenCV or a camera is missing the kiosk keeps working with touch/voice;
status() explains why the camera is off.
"""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path
from typing import Callable


MODEL_NAME = "haarcascade_frontalface_default.xml"
BUNDLED_MODEL = Path(__file__).resolve().parent / "models" / MODEL_NAME


def load_face_model(cv2):
    """The face model ships with the kiosk; OpenCV's own copy is the fallback."""
    candidates = [BUNDLED_MODEL]
    data_dir = getattr(getattr(cv2, "data", None), "haarcascades", "")
    if data_dir:
        candidates.append(Path(data_dir) / MODEL_NAME)
    for path in candidates:
        if path.exists():
            c = cv2.CascadeClassifier(str(path))
            if not c.empty():
                return c
    return None


class PresenceDetector:
    def __init__(self, on_arrive: Callable[[], None], on_present: Callable[[], None] | None = None,
                 on_leave: Callable[[], None] | None = None, camera_index: int = 0,
                 min_face_frac: float = 0.10, frames_needed: int = 3,
                 leave_seconds: float = 6.0, interval: float = 0.15):
        self.on_arrive = on_arrive
        self.on_present = on_present
        self.on_leave = on_leave
        self.camera_index = int(camera_index)
        self.min_face_frac = float(min_face_frac)
        self.frames_needed = max(1, int(frames_needed))
        self.leave_seconds = float(leave_seconds)
        self.interval = float(interval)
        self.state = "off"          # off | starting | watching | error
        self.error = ""
        self.present = False
        self.faces_seen = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # ── public ────────────────────────────────────────────────────────────
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self.state, self.error = "starting", ""
        self._thread = threading.Thread(target=self._run, name="presence", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def status(self) -> dict:
        return {"state": self.state, "error": self.error, "present": self.present}

    # ── detection logic (camera-independent, unit-tested) ─────────────────
    def feed(self, near_face: bool, now: float | None = None) -> None:
        """Update presence from one frame's result."""
        now = time.monotonic() if now is None else now
        if near_face:
            self.faces_seen += 1
            self._last_face = now
            if not self.present and self.faces_seen >= self.frames_needed:
                self.present = True
                self._safe(self.on_arrive)
            elif self.present and self.on_present:
                self._safe(self.on_present)
        else:
            self.faces_seen = 0
            if self.present and now - getattr(self, "_last_face", now) >= self.leave_seconds:
                self.present = False
                if self.on_leave:
                    self._safe(self.on_leave)

    @staticmethod
    def _safe(fn) -> None:
        try:
            fn()
        except Exception as e:
            print(f"[Camera] callback error: {e}")

    # ── camera thread ─────────────────────────────────────────────────────
    def _run(self) -> None:
        try:
            import cv2  # noqa: WPS433  (optional dependency)
        except Exception:
            self.state, self.error = "error", "opencv_missing"
            print("[Camera] OpenCV not installed - customer detection is off")
            return
        cascade = load_face_model(cv2)
        if cascade is None:
            self.state, self.error = "error", "no_face_model"
            print("[Camera] face model missing - customer detection is off")
            return
        cap = None
        fails = 0
        while not self._stop.is_set():
            if cap is None:
                cap = self._open(cv2)
                if cap is None:
                    self.state, self.error = "error", "no_camera"
                    self._stop.wait(10)          # try again later (camera unplugged / busy)
                    continue
                self.state, self.error = "watching", ""
                print(f"[Camera] watching for customers (camera {self.camera_index})")
            ok, frame = cap.read()
            if not ok or frame is None:
                fails += 1
                if fails > 20:
                    cap.release()
                    cap, fails = None, 0
                    print("[Camera] lost the camera - retrying")
                self._stop.wait(0.3)
                continue
            fails = 0
            try:
                self.feed(self._near_face(cv2, cascade, frame))
            except Exception as e:
                print(f"[Camera] frame error: {e}")
            self._stop.wait(self.interval)
        if cap is not None:
            cap.release()
        self.state = "off"

    def _open(self, cv2):
        backends = [cv2.CAP_DSHOW, cv2.CAP_MSMF, cv2.CAP_ANY] if sys.platform == "win32" else [cv2.CAP_ANY]
        for be in backends:
            try:
                cap = cv2.VideoCapture(self.camera_index, be)
                if cap is not None and cap.isOpened():
                    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
                    ok, _ = cap.read()
                    if ok:
                        return cap
                if cap is not None:
                    cap.release()
            except Exception:
                pass
        return None

    def _near_face(self, cv2, cascade, frame) -> bool:
        h, w = frame.shape[:2]
        if w > 640:
            scale = 640.0 / w
            frame = cv2.resize(frame, (640, int(h * scale)))
            h, w = frame.shape[:2]
        gray = cv2.equalizeHist(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY))
        min_side = max(40, int(w * self.min_face_frac))
        faces = cascade.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=6,
                                         minSize=(min_side, min_side))
        return len(faces) > 0
