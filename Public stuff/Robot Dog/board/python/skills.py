"""The dog's skills: everything a plan is allowed to contain.

A plan is JSON, the same whether it comes from the rule parser (stage 1)
or the LLM (stage 3):

    {"steps": [{"skill": "matrix_text", "text": "Hi"},
               {"skill": "send", "topic": "fred", "text": "I am done"}]}
or
    {"refuse": "why not"}

SKILLS below is the single source of truth: the validator checks plans
against it, the executor runs it, and (later) the LLM prompt and grammar
are generated from it.

Each skill is a generator: it starts something, then `yield`s once per main
loop tick until it's finished, so the main loop keeps sending heartbeats,
scrolling text and answering "stop" in the meantime.
"""

import math
import time

import config

# Must match display.FACES (checked there). Kept here so planning code
# doesn't need numpy (the benchmarks run on the board's plain Python).
FACE_NAMES = ["confused", "dead", "excited", "happy", "heart", "neutral", "sad",
              "sleepy", "startled", "thinking"]

REPORTABLE = {
    "yaw": "heading in degrees (0-359, counter-clockwise from where it started)",
    "pitch": "nose up/down tilt in degrees",
    "roll": "side tilt in degrees",
    "state": "what it is doing",
    "uptime": "how long it has been running",
}


class SkillFailed(Exception):
    """A move was stopped by a reflex, got stuck or timed out."""


# ---------------------------------------------------------------- specs ----
# arg spec: (type, ...) where type is
#   "str", max_len            "float", lo, hi        "int", lo, hi
#   "enum", [choices]         "topic"                "list", [choices]
# A default of REQUIRED means the plan must give it.
REQUIRED = object()

SKILLS = {
    "matrix_text": {"desc": "show text on the LED matrix",
                    "args": {"text": (("str", 60), REQUIRED)}, "secs": 3},
    "face": {"desc": "show a face on the LED matrix",
             "args": {"name": (("enum", FACE_NAMES), REQUIRED)}, "secs": 0.5},
    "send": {"desc": "publish a message over MQTT (text omitted = report results, or 'done')",
             "args": {"topic": (("topic",), None), "text": (("str", 200), None)},
             "secs": 0.1},
    "report": {"desc": "measure values to include in the next send",
               "args": {"what": (("list", sorted(REPORTABLE)), REQUIRED)}, "secs": 0.1},
    "forward": {"desc": "drive forward",
                "args": {"seconds": (("float", 0.2, 5.0), 1.0)}, "secs": None},
    "back": {"desc": "drive backward",
             "args": {"seconds": (("float", 0.2, 3.0), 1.0)}, "secs": None},
    "turn": {"desc": "turn in place (degrees, + = left, - = right)",
             "args": {"degrees": (("float", -720, 720), REQUIRED)}, "secs": None},
    "spin": {"desc": "spin all the way around",
             "args": {"times": (("int", 1, 3), 1),
                      "direction": (("enum", ["left", "right"]), "left")}, "secs": None},
    "wiggle": {"desc": "excited little wiggle", "args": {}, "secs": 1.5},
    "head_tilt": {"desc": "confused head tilt", "args": {}, "secs": 1.5},
    "sit": {"desc": "stop and sit politely", "args": {}, "secs": 1.0},
    "wag": {"desc": "wag the tail",
            "args": {"times": (("int", 1, 10), 4)}, "secs": None},
    "play_dead": {"desc": "flop over and play dead",
                  "args": {"seconds": (("float", 1, 10), 3)}, "secs": None},
    "chase_tail": {"desc": "spin around chasing its tail", "args": {}, "secs": 5},
    "heel": {"desc": "find the nearest person with the camera and walk up to them",
             "args": {}, "secs": 45},
    "wait": {"desc": "pause",
             "args": {"seconds": (("float", 0.1, 10), 1)}, "secs": None},
}


def estimate_seconds(step):
    spec = SKILLS[step["skill"]]
    if spec["secs"] is not None:
        return spec["secs"]
    s = step["skill"]
    if s in ("forward", "back", "wait", "play_dead"):
        return step["seconds"] + (1 if s == "play_dead" else 0)
    if s == "turn":
        return 1 + abs(step["degrees"]) / 120
    if s == "spin":
        return 1 + 3 * step["times"]
    if s == "wag":
        return 0.4 * step["times"] + 0.5
    return 2


# -------------------------------------------------------------- context ----
class Context:
    """What skills get to touch."""

    def __init__(self, robot, display, publish, started):
        self.robot = robot
        self.display = display
        self.publish = publish          # publish(topic, text)
        self.started = started          # app start time (for uptime)
        self.measured = {}              # report() fills, send() empties
        self.sent_any = False
        self.doing = ""
        self.vision = None              # vision.Vision on the board
        self.heel_last = None
        self.log = print                # main.py swaps in the app logger

    def measure(self, what):
        s = self.robot.snapshot()
        if what == "yaw":
            return f"{round(s['yaw']) % 360}°"
        if what == "pitch":
            return f"{s['pitch']:.0f}°"
        if what == "roll":
            return f"{s['roll']:.0f}°"
        if what == "uptime":
            m = int(time.time() - self.started) // 60
            return f"{m // 60} h {m % 60} min" if m >= 60 else f"{m} min"
        if what == "state":
            return self.doing or "idle"
        return "?"


def _wait_motion(ctx, action_id, what):
    while True:
        r = ctx.robot.result(action_id)
        if r is None:
            yield
            continue
        if r == "ok":
            return
        raise SkillFailed({"stuck": f"got stuck during {what}",
                           "reflex": f"stopped {what} (a reflex fired: picked up and turned, bumped or tipped)",
                           "timeout": f"couldn't finish {what} in time",
                           "cancelled": f"{what} was cancelled"}.get(r, f"{what} failed: {r}"))


def _pause(seconds):
    end = time.time() + seconds
    while time.time() < end:
        yield


# --------------------------------------------------------------- skills ----
def sk_matrix_text(ctx, text):
    ctx.display.show_text(text)
    t0 = time.time()
    # let a still word sit for a moment, or a scrolling one pass once
    while time.time() - t0 < 1.0 or not ctx.display.text_shown_once():
        if time.time() - t0 > 15:
            break
        yield


def sk_face(ctx, name):
    ctx.display.show_face(name)
    yield from _pause(0.5)


def sk_send(ctx, topic=None, text=None):
    if text is None:
        if ctx.measured:
            text = ", ".join(f"{k} {v}" for k, v in ctx.measured.items())
        else:
            text = "done"
    else:
        # the LLM may write "my yaw is {yaw}": fill in fresh values
        for key in REPORTABLE:
            if "{" + key + "}" in text:
                text = text.replace("{" + key + "}", ctx.measure(key))
    for t in resolve_topic(topic):
        ctx.publish(t, text)
    ctx.measured = {}
    ctx.sent_any = True
    yield


def sk_report(ctx, what):
    for w in what:
        ctx.measured[w] = ctx.measure(w)
    yield


def sk_forward(ctx, seconds=1.0, speed=None):
    i = ctx.robot.drive(speed or config.DRIVE_SPEED, seconds * 1000)
    yield from _wait_motion(ctx, i, "driving forward")


def sk_back(ctx, seconds=1.0):
    i = ctx.robot.drive(-config.DRIVE_SPEED, seconds * 1000)
    yield from _wait_motion(ctx, i, "backing up")


def sk_turn(ctx, degrees):
    i = ctx.robot.turn_by(degrees, config.TURN_SPEED)
    yield from _wait_motion(ctx, i, f"the {abs(degrees):.0f}° turn")


def sk_spin(ctx, times=1, direction="left"):
    sign = 1 if direction == "left" else -1
    for _ in range(times):   # one lap per turn command keeps each closed-loop turn short
        i = ctx.robot.turn_by(sign * 360, config.TURN_SPEED)
        yield from _wait_motion(ctx, i, "the spin")


def sk_wiggle(ctx):
    ctx.display.show_face("excited")
    for _ in range(3):
        i = ctx.robot.raw(-55, 55, 180)
        yield from _wait_motion(ctx, i, "the wiggle")
        i = ctx.robot.raw(55, -55, 180)
        yield from _wait_motion(ctx, i, "the wiggle")


def sk_head_tilt(ctx):
    ctx.display.show_face("confused")
    i = ctx.robot.turn_by(20, 50)
    yield from _wait_motion(ctx, i, "the head tilt")
    yield from _pause(0.5)
    i = ctx.robot.turn_by(-20, 50)
    yield from _wait_motion(ctx, i, "the head tilt")


def sk_sit(ctx):
    ctx.robot.stop()
    ctx.display.show_face("neutral")
    yield from _pause(1.0)


def sk_wag(ctx, times=4):
    ctx.robot.tail_wag(times, 25, 400)
    ctx.display.show_face("happy")
    yield from _pause(0.4 * times + 0.5)


def sk_play_dead(ctx, seconds=3):
    i = ctx.robot.turn_by(-90, 80)       # flop sideways
    yield from _wait_motion(ctx, i, "playing dead")
    ctx.display.show_face("dead")
    yield from _pause(seconds)
    ctx.display.show_face("happy")       # ...just kidding


def sk_chase_tail(ctx):
    ctx.display.show_face("excited")
    i = ctx.robot.turn_by(540, 90)
    yield from _wait_motion(ctx, i, "chasing its tail")
    i = ctx.robot.turn_by(-180, 90)
    yield from _wait_motion(ctx, i, "chasing its tail")


def sk_wait(ctx, seconds=1):
    yield from _pause(seconds)


# ---- heel: find a person and walk up to them --------------------------------
# Stop-and-look: the detector manages a few frames per second on this CPU
# and a moving camera blurs, so: look -> turn to centre them -> short hop ->
# look again. Close enough = their body fills most of the frame.
HEEL_FOV_DEG = 60          # webcam's horizontal field of view (approx.)
HEEL_CENTRED = 0.20        # |x| below this counts as straight ahead (x is -1..1)
# Arrived = person's box this WIDE (fraction of frame). Height doesn't work:
# the camera sits 1.5" off the floor tilted up, so a person 2 m away already
# fills 92% of the frame height. Measured width: 0.30 at 1.5-2 m, 0.59 at 40-50 cm.
HEEL_ARRIVED_W = 0.40
HEEL_CLOSE_W = 0.28         # lost you right after seeing you this close = arrived
                            # (camera 1.5" up only sees legs up close)
HEEL_FINAL_CM = 85         # blind last stretch after 'close enough'
HEEL_HOP_S = 0.6           # each forward hop (~18 cm at 30 cm/s)
HEEL_TIMEOUT_S = 45
HEEL_MIRROR = 1            # +1: camera image is mirrored (measured); -1 if not


def _look(ctx, wait=2.5):
    """Hold still briefly and return a fresh person detection (or None)."""
    t0 = time.time()
    while time.time() - t0 < wait:
        ctx.vision.want(2.0)
        # t = when the photo was taken; detection itself takes ~0.7 s, so allow
        # 2 s of age. The t0 check is what guarantees a post-turn photo.
        d = ctx.vision.latest(max_age=2.0)
        if d and d["t"] > t0 + 0.15:      # a frame taken after we stopped moving
            return d
        yield
    return None


HEEL_TURN_TOL = 40          # x10 deg: heel turns finish within 4 deg (tiny turns
                            # with the normal 1.5 deg overshot back and forth)
HEEL_MIN_TURN = 10          # deg: smaller turns can't be done cleanly


def _heel_turn(ctx, degrees, what):
    """A turn that never kills heel: a timeout just means 'look again'."""
    if abs(degrees) < HEEL_MIN_TURN:
        degrees = HEEL_MIN_TURN if degrees > 0 else -HEEL_MIN_TURN
    i = ctx.robot.turn_by(degrees, config.TURN_SPEED)
    r = None
    while r is None:
        r = ctx.robot.result(i)
        yield
    if r == "timeout":
        ctx.robot.stop()
        ctx.log(f"heel: {what} timed out, looking again")
    elif r != "ok":
        raise SkillFailed(f"{what} failed ({r})")


def sk_heel(ctx):
    ctx.robot.set_param("turn_tol", HEEL_TURN_TOL)
    try:
        yield from _heel(ctx)
    finally:
        ctx.robot.set_param("turn_tol", 15)


def _heel(ctx):
    if ctx.vision is None or ctx.vision.error:
        raise SkillFailed(f"I can't see: {getattr(ctx.vision, 'error', None) or 'no camera'}")
    ctx.display.show_face("excited")
    ctx.heel_last = None
    start = time.time()
    misses = 0
    sweep, swept = [], 0.0
    bumped = False
    while time.time() - start < HEEL_TIMEOUT_S:
        d = yield from _look(ctx)
        ctx.log(f"heel {time.time() - start:4.1f}s: " + (
            f"person x={d['x']:+.2f} w={d['w']:.2f} conf={d['conf']:.0f} of {d.get('n', 1)}" if d else
            f"nobody (fps {ctx.vision.fps:.1f})"))
        if d is None:
            last = ctx.heel_last
            if (misses == 0 and last and last["w"] >= HEEL_CLOSE_W
                    and abs(last["x"]) < 0.35):
                ctx.log("heel: lost you up close and centred -> arrived")
                break
            misses += 1
            if misses == 1:                       # one missed frame: look again first
                continue
            if misses == 2:
                # sweep: 90 deg toward where you were last seen (mirrored image:
                # +x = Rover's left), then across to 90 deg the other way
                side = 1 if not last or HEEL_MIRROR * last["x"] >= 0 else -1
                sweep = [side * 30] * 3 + [-side * 30] * 6
                swept = 0.0
            if not sweep:                         # looked +-90 deg: give up, face front
                if swept:
                    yield from _heel_turn(ctx, -swept, "turning back")
                raise SkillFailed("I couldn't find anyone")
            step = sweep.pop(0)
            swept += step
            yield from _heel_turn(ctx, step, "looking around")
            continue
        misses = 0
        ctx.heel_last = d
        if d["w"] >= HEEL_ARRIVED_W:
            break
        if abs(d["x"]) > HEEL_CENTRED:
            # The webcam image is MIRRORED: turning left moved the person
            # further left in the picture (x -0.24 -> -0.48, then lost).
            # So a person at +x is really on Rover's left -> turn left (+deg).
            yield from _heel_turn(ctx, HEEL_MIRROR * d["x"] * HEEL_FOV_DEG / 2, "turning toward you")
            continue
        i = ctx.robot.drive(config.DRIVE_SPEED, HEEL_HOP_S * 1000)
        r = None
        while r is None:
            r = ctx.robot.result(i)
            yield
        if r == "reflex":                          # bumped into their feet: already there
            bumped = True
            break
        if r != "ok":
            raise SkillFailed(f"heel was interrupted ({r})")
    else:
        raise SkillFailed("it took too long to reach you")
    ctx.robot.stop()
    if not bumped:
        # the camera loses you / thinks it's close ~0.5 m early: finish the
        # last bit blind, straight at where you were (the bump reflex stops it)
        ctx.log(f"heel: final {HEEL_FINAL_CM} cm")
        i = ctx.robot.drive(config.DRIVE_SPEED, HEEL_FINAL_CM / config.CM_PER_SECOND * 1000)
        r = None
        while r is None:
            r = ctx.robot.result(i)
            yield
        ctx.robot.stop()
    ctx.display.show_face("heart")
    ctx.robot.tail_wag(6, 30, 350)              # "I found you!" wag
    yield from _pause(2.4)


RUNNERS = {name: globals()["sk_" + name] for name in SKILLS}


def resolve_topic(topic):
    """Topic(s) to publish a reply to: a list. A bare name like "fred" goes
    to both "fred" and "ME193/q/fred" (see config.BARE_TOPIC_PREFIX)."""
    if not topic:
        return [config.REPLY_TOPIC]
    if "/" not in topic and config.BARE_TOPIC_PREFIX:
        return [topic, config.BARE_TOPIC_PREFIX + topic]
    return [topic]


def describe_skills():
    """One line per skill, for refusals (and later the LLM prompt)."""
    return ", ".join(n.replace("_", " ") for n in SKILLS if n not in ("send", "report", "wait"))
