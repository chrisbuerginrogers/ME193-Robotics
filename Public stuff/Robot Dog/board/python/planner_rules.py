"""Stage 1 planner: hand-written rules, no LLM.

Turns a command into the same plan JSON the LLM will produce later. It's
the robot's first working brain, the fallback if the LLM is unavailable,
and the "no model" baseline in the model comparison.

How it works: pull out quoted text, split the command into clauses at
"then" / "and" / commas, and match each clause against a few patterns. If
ANY clause isn't understood, the whole command is refused: half-doing a
command is worse than asking.

Matching ignores case, but text and topics keep the case they were typed
in (MQTT topics are case-sensitive).
"""

import re

import config
from skills import describe_skills

I = re.I
NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "once": 1, "two": 2, "twice": 2,
                "three": 3, "thrice": 3, "four": 4, "five": 5, "six": 6,
                "seven": 7, "eight": 8, "nine": 9, "ten": 10}
NUM = r"(\d+(?:\.\d+)?|" + "|".join(NUMBER_WORDS) + r")"

# words someone might ask about, mapped to what the dog can report; anything
# in UNKNOWN_MEASURES is passed through so the validator refuses it politely
MEASURE_WORDS = {"yaw": "yaw", "heading": "yaw", "direction": "yaw", "angle": "yaw",
                 "pitch": "pitch", "roll": "roll", "uptime": "uptime", "state": "state",
                 "status": "state", "doing": "state"}
UNKNOWN_MEASURES = ["battery", "temperature", "speed", "distance", "location",
                    "position", "weather", "time"]
FILLER = re.compile(r"^(please|ok(ay)?|now|hey|hi|hello|good (boy|dog)|"
                    + re.escape(config.DOG_NAME) + r")?[.!]*$", I)

QUOTE_RE = re.compile(r"\"([^\"]*)\"|“([^”]*)”|(?<![A-Za-z])'([^']+)'(?![A-Za-z])")
SPLIT_RE = re.compile(r"\s*(?:,|;|\band then\b|\bthen\b|\bafter that\b|\band\b)\s*", I)
TOPIC_CHARS = r"[^\s\"']+"


def _num(s, default=None):
    if s is None:
        return default
    s = s.lower()
    return NUMBER_WORDS[s] if s in NUMBER_WORDS else float(s)


def _restore(text, quotes):
    return re.sub(r"QT(\d+)", lambda m: quotes[int(m.group(1))], text)


def plan(command):
    quotes = []

    def stash(m):
        quotes.append(next(g for g in m.groups() if g is not None))
        return f" QT{len(quotes) - 1} "

    s = QUOTE_RE.sub(stash, command.strip())
    s = re.sub(r"\s+", " ", s).strip().rstrip(".!")
    # keep "yaw and pitch" together as one clause
    s = re.sub(r"\b(yaw|heading|pitch|roll|uptime)\s+and\s+(?=(yaw|heading|pitch|roll|uptime)\b)",
               r"\1 + ", s, flags=I)
    # strip a leading "Rover," / "hey Rover"
    s = re.sub(r"^(hey\s+)?" + re.escape(config.DOG_NAME) + r"\b[,!]?\s*", "", s, flags=I)

    steps = []
    for clause in [c.strip() for c in SPLIT_RE.split(s) if c and c.strip()]:
        if FILLER.match(clause):
            continue
        got = _clause(clause, quotes)
        if got is None:
            shown = _restore(clause, quotes)
            return {"refuse": f"I don't know how to \"{shown}\". I can: {describe_skills()}."}
        steps.extend(got)
    if not steps:
        return {"refuse": "I didn't hear a command."}
    return {"steps": steps}


def _clause(c, quotes):
    """One clause -> list of steps, or None if not understood."""
    # ---- talking back over MQTT / reporting ------------------------------
    if re.search(r"\b(send|publish|tell|reply|respond|message|let me know|report|text me|"
                 r"what(?:'s| is| are)|how long)\b", c, I) and not re.search(
                 r"\b(matrix|screen|display|leds?)\b", c, I):
        return _send_clause(c, quotes)

    # ---- faces -------------------------------------------------------------
    m = re.search(r"\b(happy|sad|excited|sleepy|confused|dead|startled|neutral|thinking)\s+face\b"
                  r"|\b(heart)\b", c, I)
    if m and re.search(r"\b(show|make|do|give|draw|display|put|look)\b", c, I):
        return [{"skill": "face", "name": (m.group(1) or m.group(2)).lower()}]

    # ---- text on the matrix ------------------------------------------------
    m = re.match(r"^(?:type|write|show|display|put|print|spell|scroll|say)\s+(?:out\s+)?(?P<t>.+?)"
                 r"(?:\s+(?:on|onto|to|across|in)\s+(?:the\s+|your\s+)?(?:led\s*)?"
                 r"(?:matrix|screen|display|leds?|face))?$", c, I)
    if m:
        text = _restore(m.group("t"), quotes).strip()
        return [{"skill": "matrix_text", "text": text}] if text else None

    # ---- tricks --------------------------------------------------------------
    if re.search(r"\b(heel|come (here|to me|over)|find me|follow me|approach|walk up to)\b", c, I):
        return [{"skill": "heel"}]
    if re.search(r"\b(stop|halt|freeze|stay|sit)\b", c, I):
        return [{"skill": "sit"}]
    if re.search(r"\bwag\b", c, I):
        m = re.search(NUM + r"\s+times?\b", c, I)
        return [{"skill": "wag", "times": int(_num(m.group(1), 4)) if m else 4}]
    if re.search(r"\b(head tilt|tilt your head|tilt head)\b", c, I):
        return [{"skill": "head_tilt"}]
    if re.search(r"\bplay dead\b|\bbang\b", c, I):
        return [{"skill": "play_dead"}]
    if re.search(r"\bchase\b.*\btail\b", c, I):
        return [{"skill": "chase_tail"}]
    if re.search(r"\b(wiggle|dance|shake)\b", c, I):
        return [{"skill": "wiggle"}]
    if re.search(r"\b(bark|speak|woof)\b", c, I):
        return [{"skill": "matrix_text", "text": "WOOF!"}]
    m = re.search(r"\b(wait|pause)\b(?:\s+(?:for\s+)?" + NUM + r"\s*(?:s|sec|secs|seconds?)\b)?", c, I)
    if m:
        return [{"skill": "wait", "seconds": _num(m.group(2), 1)}]

    # ---- spinning / turning ----------------------------------------------
    right = re.search(r"\b(right|clockwise)\b", c, I) and not re.search(r"counter", c, I)
    if re.search(r"\b(spin|twirl|roll over|circle)\b", c, I):
        m = re.search(NUM + r"\s+times?\b|\b(once|twice|thrice)\b", c, I)
        times = int(_num(m.group(1) or m.group(2))) if m else 1
        return [{"skill": "spin", "times": times, "direction": "right" if right else "left"}]
    if re.search(r"\b(turn|rotate)\b", c, I):
        if re.search(r"\baround\b", c, I):
            deg = 180.0
        else:
            m = re.search(NUM + r"\s*(?:°|deg|degrees?)?", c, I)
            deg = _num(m.group(1), 90) if m else 90.0
        return [{"skill": "turn", "degrees": -deg if right else deg}]

    # ---- driving -------------------------------------------------------------
    back = re.search(r"\b(back(?:ward|wards)?|reverse|back up)\b", c, I)
    fwd = re.search(r"\b(go|drive|move|walk|run|forward|ahead|come|straight)\b", c, I)
    if back or fwd:
        secs = 1.5 if re.search(r"\bcome\b", c, I) else 1.0
        m = re.search(NUM + r"\s*(s|sec|secs|seconds?|cm|centimeters?|m|meters?|"
                            r"in|inch(?:es)?|ft|feet|foot)\b", c, I)
        if m:
            n, unit = _num(m.group(1)), m.group(2).lower()
            if unit.startswith("s"):
                secs = n
            else:
                cm = n * {"c": 1, "m": 100, "i": 2.54, "f": 30.48}[unit[0]]
                secs = cm / config.CM_PER_SECOND
        return [{"skill": "back" if back else "forward", "seconds": secs}]
    return None


def _send_clause(c, quotes):
    topic = None
    m = re.search(r"\b(?:on|to|over|via)?\s*(?:the\s+)?topic\s+(?:QT(\d+)|(" + TOPIC_CHARS + r"))", c, I)
    if m:
        topic = quotes[int(m.group(1))] if m.group(1) is not None else m.group(2)
        c = (c[:m.start()] + " " + c[m.end():]).strip()

    # explicit message: a quoted string, "message ..." / "saying ...",
    # or "send <words> (over mqtt)"
    text = None
    q = re.search(r"QT(\d+)", c)
    if q:
        text = quotes[int(q.group(1))]
    else:
        m = re.search(r"\b(?:message|saying|that says|the words?|say)\s+(.+)$", c, I)
        m2 = re.match(r"^(?:send|publish)\s+(?!back\b|me\b|it\b|that\b|a message\b)(.+?)"
                      r"(?:\s+(?:on|over|via|by|using)\s+mqtt)?$", c, I)
        if m:
            text = m.group(1).strip()
        elif re.search(r"\b(done|finished|complete)\b", c, I):
            text = "I am done"
        elif m2:
            text = m2.group(1).strip()

    steps = []
    asked = [MEASURE_WORDS[w.lower()]
             for w in re.findall(r"\b(" + "|".join(MEASURE_WORDS) + r")\b", c, I)]
    asked += [w for w in UNKNOWN_MEASURES if re.search(r"\b" + w + r"\b", c, I)]
    if asked and text is None:
        steps.append({"skill": "report", "what": list(dict.fromkeys(asked))})
    if not asked and text is None and topic is None and not re.search(r"\b(back|me|mqtt)\b", c, I):
        return None
    step = {"skill": "send"}
    if topic:
        step["topic"] = topic
    if text is not None:
        step["text"] = text
    steps.append(step)
    return steps
