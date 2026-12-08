"""Rover's eyes: USB webcam + Arduino's object-detection brick (YOLOX-nano).

Runs on its own thread and never touches the Bridge. It only runs the
detector while someone asks for it (the heel skill), so the CPU stays free
for the LLM the rest of the time.

latest() -> the biggest person in view: {"x": -1..1 (left..right),
"h": box height / frame height, "area": box area / frame area, "conf", "t"}
or None.
"""

import threading
import time
from pathlib import Path


def open_camera():
    """Find the webcam by its /sys name (the board's video codec also shows
    up as /dev/videoN, and the webcam's number changes between boots).
    Same approach as the finger-lock app."""
    import cv2

    def name(n):
        try:
            return Path(f"/sys/class/video4linux/video{n}/name").read_text()
        except OSError:
            return ""
    for i in [n for n in range(10) if name(n) and "venus" not in name(n).lower()]:
        c = cv2.VideoCapture(i, cv2.CAP_V4L2)
        if c.isOpened():
            c.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            c.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            c.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            ok, _ = c.read()
            if ok:
                return c, i
        c.release()
    return None, None


class Vision:
    def __init__(self, log=print, confidence=0.45):
        self.log = log
        self.confidence = confidence
        self.lock = threading.Lock()
        self._latest = None
        self._wanted_until = 0.0
        self.fps = 0.0
        self.ok = False
        self.error = None
        self.last_raw = []
        threading.Thread(target=self._run, daemon=True).start()

    def want(self, seconds=2.0):
        """Keep detecting for the next `seconds` (call repeatedly while needed)."""
        self._wanted_until = max(self._wanted_until, time.time() + seconds)

    def latest(self, max_age=1.0):
        with self.lock:
            d = self._latest
        if d and time.time() - d["t"] <= max_age:
            return d
        return None

    def _run(self):
        try:
            import cv2
            from arduino.app_bricks.object_detection import ObjectDetection
            detector = ObjectDetection(confidence=self.confidence)
        except Exception as e:
            self.error = f"vision unavailable: {e}"
            self.log(self.error)
            return
        cap, idx = None, None
        last = time.time()
        while True:
            if time.time() > self._wanted_until:
                if cap is not None:          # idle: free the camera and CPU
                    cap.release()
                    cap = None
                time.sleep(0.1)
                continue
            if cap is None:
                cap, idx = open_camera()
                if cap is None:
                    self.error = "no camera found"
                    self.log(self.error)
                    time.sleep(2)
                    continue
                self.log(f"camera on /dev/video{idx}")
                self.ok, self.error = True, None
            # The webcam queues several frames. At ~2 detections/s a plain
            # read() returns a picture from BEFORE the last turn (the robot
            # kept seeing the person in the same spot while turning toward
            # them). So throw the queued frames away and use the newest.
            t_cap = time.time()
            for _ in range(4):
                cap.grab()
            ok, frame = cap.retrieve()
            if not ok:
                self.log("camera read failed, reopening")
                cap.release()
                cap = None
                continue
            h, w = frame.shape[:2]
            small = cv2.resize(frame, (320, 240))
            ok, jpg = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 80])
            try:
                out = detector.detect(jpg.tobytes(), image_type="jpg")
            except Exception as e:
                self.log(f"detector error: {e}")
                time.sleep(0.5)
                continue
            now = time.time()
            self.fps = 0.8 * self.fps + 0.2 / max(1e-3, now - last)
            last = now
            best = None
            people = []
            self.last_raw = [(d.get("class_name"), d.get("confidence"),
                              [round(v) for v in d.get("bounding_box_xyxy", [])])
                             for d in (out or {}).get("detection", []) or []]
            for d in (out or {}).get("detection", []) or []:
                if d.get("class_name") != "person":
                    continue
                x1, y1, x2, y2 = d["bounding_box_xyxy"]
                # tiny or unsure "people" were posters / far-off passers-by
                if (x2 - x1) / 320 < 0.08 or float(d["confidence"]) < 60:
                    continue
                area = (x2 - x1) * (y2 - y1) / (320 * 240)
                p = {"x": ((x1 + x2) / 2 / 320) * 2 - 1, "h": (y2 - y1) / 240,
                     "w": (x2 - x1) / 320,
                     "area": area, "conf": float(d["confidence"]), "t": t_cap,
                     "box": [round(v) for v in (x1, y1, x2, y2)]}
                people.append(p)
                if best is None or area > best["area"]:     # the biggest (nearest) person
                    best = p
            if best is not None:
                best["n"] = len(people)
            with self.lock:
                self._latest = best
