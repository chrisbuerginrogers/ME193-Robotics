"""Talking to the sketch: motions, tail, matrix, parameters, and the state
the sketch streams back.

BoardRobot uses the real Bridge (on the UNO Q). SimRobot fakes the same
interface on a laptop, so the whole app (MQTT, parser, executor, later the
LLM) can be tested without the robot.

Rule from the finger lock: only the main loop calls the Bridge. Bridge
callbacks (state / done / event) arrive on another thread, so they only
store data under a lock.
"""

import itertools
import math
import threading
import time
from collections import deque

# Same order as `enum Param` in sketch.ino
PARAMS = ["max_pwm", "min_pwm", "turn_kp", "turn_kd", "head_kp", "head_kd",
          "bump", "reflex", "watchdog", "ramp", "turn_tol", "tail_center",
          "right_trim", "dir", "lift_tilt"]

RESULTS = {0: "ok", 1: "timeout", 2: "stuck", 3: "reflex", 4: "cancelled"}
EVENTS = {1: "tipped", 2: "freefall", 3: "picked_up", 4: "bump", 5: "stuck",
          6: "watchdog", 7: "tap", 8: "twisted"}


class RobotBase:
    def __init__(self):
        self.lock = threading.Lock()
        self.state = {"yaw": 0.0, "pitch": 0.0, "roll": 0.0, "gz": 0.0,
                      "ax": 0.0, "ay": 0.0, "az": 9.8, "left": 0.0, "right": 0.0,
                      "action": 0, "imu_ok": True, "updated": 0.0}
        self.results = {}            # action id -> result name
        self.events = deque(maxlen=50)
        self.calibration = None
        self._ids = itertools.count(1)
        self._last_heartbeat = 0.0

    # ---- callbacks from the sketch (Bridge thread) -----------------------
    def _on_state(self, yaw, pitch, roll, gz, ax, ay, az, left, right, action, imu_ok):
        with self.lock:
            self.state.update(yaw=yaw, pitch=pitch, roll=roll, gz=gz, ax=ax, ay=ay,
                              az=az, left=left, right=right, action=action,
                              imu_ok=bool(imu_ok), updated=time.time())

    def _on_done(self, action_id, code, yaw):
        with self.lock:
            self.results[int(action_id)] = RESULTS.get(int(code), str(code))

    def _on_event(self, code, value):
        with self.lock:
            self.events.append((time.time(), EVENTS.get(int(code), str(code)), value))

    def _on_calibrated(self, bias_dps, noise_dps, zsign, moved):
        with self.lock:
            self.calibration = {"bias_dps": bias_dps, "noise_dps": noise_dps,
                                "upside_down": zsign < 0, "moved": bool(moved),
                                "time": time.time()}

    # ---- used by the main loop ---------------------------------------------
    def snapshot(self):
        with self.lock:
            return dict(self.state)

    def result(self, action_id):
        """None while the action is running, then 'ok' / 'timeout' / ..."""
        with self.lock:
            return self.results.pop(action_id, None)

    def pop_events(self):
        with self.lock:
            out = list(self.events)
            self.events.clear()
            return out

    def heading(self):
        """Yaw as a compass-style 0-359 (counter-clockwise from start)."""
        return self.snapshot()["yaw"] % 360

    # motions return an id; poll result(id)
    def drive(self, speed, ms):
        i = next(self._ids)
        self._call("drive", i, int(speed), int(ms))
        return i

    def turn_by(self, degrees, speed):
        i = next(self._ids)
        self._call("turn_by", i, int(round(degrees)), int(speed))
        return i

    def raw(self, left, right, ms):
        i = next(self._ids)
        self._call("raw", i, int(left), int(right), int(ms))
        return i

    def stop(self):
        self._call("stop")

    def calibrate(self):
        self._call("calibrate")

    def zero_yaw(self):
        self._call("zero_yaw")

    def set_param(self, name, value):
        self._call("set_param", PARAMS.index(name), int(value))

    def tail_wag(self, count=4, amplitude=25, period_ms=400):
        self._call("tail", 2, int(count), int(amplitude), int(period_ms))

    def tail_angle(self, angle):
        self._call("tail", 1, int(angle), 0, 0)

    def tail_off(self):
        self._call("tail", 0, 0, 0, 0)

    def draw(self, frame):
        raise NotImplementedError

    def tick(self):
        """Heartbeat so the sketch's watchdog knows Linux is alive."""
        now = time.time()
        if now - self._last_heartbeat > 0.2:
            self._last_heartbeat = now
            self._call("heartbeat")

    def _call(self, name, *args):
        raise NotImplementedError


class BoardRobot(RobotBase):
    def __init__(self):
        super().__init__()
        from arduino.app_utils import Bridge, Frame
        self._bridge = Bridge
        self._Frame = Frame
        Bridge.provide("state", self._on_state)
        Bridge.provide("done", self._on_done)
        Bridge.provide("event", self._on_event)
        Bridge.provide("calibrated", self._on_calibrated)

    def _call(self, name, *args):
        self._bridge.call(name, *args)

    def draw(self, frame):
        self._bridge.call("draw", self._Frame(frame).to_board_bytes())


class SimRobot(RobotBase):
    """Pretend robot: yaw follows the wheel speeds, moves finish on time.
    Prints the LED matrix when it changes (unless quiet)."""

    DEG_PER_S_AT_FULL = 300.0     # spin rate with wheels at +-100%

    def __init__(self, quiet=False, print_fn=print):
        super().__init__()
        self.quiet = quiet
        self.print = print_fn
        self.action = None        # dict describing the running action
        self.yaw = 0.0
        self.l = self.r = 0.0
        self.last = time.time()
        self.tail = "rest"

    def _call(self, name, *args):
        now = time.time()
        if name in ("drive", "turn_by", "raw"):
            if self.action:
                self._on_done(self.action["id"], 4, self.yaw)
            i = args[0]
            if name == "drive":
                self.action = {"id": i, "kind": "drive", "speed": args[1],
                               "until": now + args[2] / 1000}
            elif name == "turn_by":
                self.action = {"id": i, "kind": "turn", "target": self.yaw + args[1],
                               "speed": args[2], "until": now + 1.5 + abs(args[1]) / 50}
            else:
                self.action = {"id": i, "kind": "raw", "l": args[1], "r": args[2],
                               "until": now + args[3] / 1000}
        elif name == "stop" and self.action:
            self._on_done(self.action["id"], 4, self.yaw)
            self.action = None
        elif name == "zero_yaw":
            self.yaw = 0.0
        elif name == "calibrate":
            self._on_calibrated(0.0, 0.05, 1, 0)
        elif name == "tail":
            self.tail = {0: "rest", 1: f"angle {args[1]}", 2: f"wag x{args[1]}"}[args[0]]
            if not self.quiet:
                self.print(f"[sim] tail: {self.tail}")

    def draw(self, frame):
        if not self.quiet:
            from display import ascii_frame
            self.print("[sim] matrix:\n" + ascii_frame(frame))

    def tick(self):
        now = time.time()
        dt, self.last = now - self.last, now
        a = self.action
        self.l = self.r = 0.0
        if a:
            if a["kind"] == "drive":
                self.l = self.r = a["speed"]
            elif a["kind"] == "raw":
                self.l, self.r = a["l"], a["r"]
            elif a["kind"] == "turn":
                e = a["target"] - self.yaw
                out = max(-a["speed"], min(a["speed"], 2.0 * e))
                self.l, self.r = -out, out
                if abs(e) < 1.0:
                    self.yaw = a["target"]
                    self._on_done(a["id"], 0, self.yaw)
                    self.action = None
            if self.action and now >= a["until"]:
                self._on_done(a["id"], 0 if a["kind"] != "turn" else 1, self.yaw)
                self.action = None
        self.yaw += (self.r - self.l) / 200 * self.DEG_PER_S_AT_FULL * dt
        self._on_state(self.yaw, 0.0, 0.0, 0.0, 0.0, 0.0, 9.8, self.l, self.r,
                       0 if not self.action else 1, 1)


def make_robot(sim=False, quiet=False):
    if not sim:
        try:
            return BoardRobot()
        except ImportError:
            pass
    return SimRobot(quiet=quiet)
