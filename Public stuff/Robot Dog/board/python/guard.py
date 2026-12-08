"""Intent guard: checks an LLM plan against the user's actual words.

The benchmark showed what a sub-1B model gets wrong. It isn't JSON (the
grammar fixes that), it's judgement:
  - it adds an unrequested "send" to almost everything
  - it makes things up: "capital of France?" -> shows "Paris"
  - it never refuses: "jump over the table" -> wag + spin
  - it flips left and right

So: the LLM proposes, this module verifies. Each rule is small and
explainable:
  1. Grounding: every step needs a trigger word for its skill in the
     command ("spin" needs spin/twirl/circle/...). Ungrounded step -> refuse.
  2. Coverage: every clause of the command needs at least one grounded
     step. "spin twice and then open the door" -> "open the door" isn't
     covered -> refuse instead of half-doing it.
  3. Copying: text shown or sent, and topics, must come from the command.
     No made-up answers.
  4. Replies only when asked: a "send" with no reply words is dropped.
  5. Direction: "right" means negative degrees, whatever the model wrote.
  6. Safety words (stairs, edge, forever...) -> refuse.

check(command, plan) returns a fixed plan, or raises GuardRejected.
"""

import re

I = re.I
# words that justify each skill
TRIGGERS = {
    "matrix_text": r"type|write|show|display|put|print|spell|say|scroll|text|word|matrix|screen|led|bark|woof|speak",
    "face": r"face|look|show|happy|sad|excited|sleepy|confused|dead|heart|startled|neutral|thinking|smile|love|frown",
    "send": r"tell|send|reply|respond|message|report|let me know|text me|publish|mqtt|topic|what|how|which|done|finished",
    "report": r"yaw|heading|direction|angle|facing|pitch|roll|tilt|uptime|how long|running|state|status|doing|tell|report|what",
    "forward": r"forward|go|drive|move|walk|run|ahead|come|straight|here",
    "back": r"back|backward|backwards|reverse",
    "turn": r"turn|rotate|face|around|left|right|degrees?|°|other way",
    "spin": r"spin|twirl|circle|around|roll over|rotate|360",
    "wiggle": r"wiggle|dance|shake|wobble",
    "head_tilt": r"tilt|head|confused",
    "sit": r"sit|stay|stop|down|halt|freeze|rest",
    "wag": r"wag|tail",
    "play_dead": r"dead|bang|lie down|play",
    "chase_tail": r"chase|tail",
    "wait": r"wait|pause|seconds?|sec|moment",
    "heel": r"heel|come|follow|find|approach|over here|to me|walk up",
}
REPLY_WORDS = TRIGGERS["send"]
MEASURE_WORDS = {"yaw": r"yaw|heading|direction|angle|facing",
                 "pitch": r"pitch|tilt|angle",
                 "roll": r"roll|tilt|angle",
                 "uptime": r"uptime|how long|running|been on",
                 "state": r"state|status|doing"}
HEEL_INTENT = r"\bheel\b|come (here|to me|over)|over here|follow me|find me|walk up to me"
UNSAFE = r"stairs?|edge|off the table|forever|cliff|ledge|fall|crash|into the wall|as fast as"
FILLER_CLAUSE = (r"^(please|ok(ay)?|now|hey|hi|hello|(be a )?good (boy|dog)|rover|for me|a bit|"
                 r"quickly|again)?[\s.!?]*$")
# matrix text needs a reason to think it's meant for the display
DISPLAY_INTENT = r"matrix|screen|display|leds?|face|type|spell|say|show|bark|woof|speak|scroll"
NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
                "seven": 7, "eight": 8, "nine": 9, "ten": 10, "once": 1, "twice": 2, "thrice": 3}
COUNT_RE = re.compile(r"\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+times\b"
                      r"|\b(once|twice|thrice)\b", I)
NOT_A_TURN = r"turn (on|off)|turn (it|that|this) (on|off)"
DONE_WORDS = r"done|finished|complete"


def _count(command):
    """How many times the user asked for, from their own words (or None)."""
    m = COUNT_RE.search(command)
    if not m:
        return None
    w = (m.group(1) or m.group(2)).lower()
    return int(w) if w.isdigit() else NUMBER_WORDS[w]
SPLIT_RE = re.compile(r"\s*(?:,|;|\band then\b|\bthen\b|\bafter that\b|\band\b)\s*", I)


class GuardRejected(Exception):
    pass


def _has(pattern, text):
    return re.search(r"\b(?:" + pattern + r")\b", text, I) is not None


def _words(s):
    return [w for w in re.findall(r"[a-z0-9]+", s.lower()) if w]


def _grounded_text(text, command):
    """Shown/sent text must be made of the command's own words."""
    cmd = set(_words(command))
    ws = _words(text)
    return bool(ws) and all(w in cmd for w in ws)


def check(command, plan):
    if "refuse" in plan:
        return plan
    if _has(UNSAFE, command):
        raise GuardRejected("that sounds unsafe for a small robot")
    if _has(NOT_A_TURN, command):
        raise GuardRejected("I can't switch things on or off")
    steps = [dict(s) for s in plan.get("steps", [])]
    # the model sometimes writes "spin twice" as two spin steps: merge repeats
    merged = []
    for s in steps:
        if (merged and s.get("skill") in ("spin", "wag") and merged[-1].get("skill") == s.get("skill")
                and merged[-1].get("direction") == s.get("direction")):
            continue
        merged.append(s)
    steps = merged
    need_done_text = False
    wants_reply = _has(REPLY_WORDS, command)
    # clauses that mention turning, in order: the i-th turn step takes its
    # direction from the i-th of these ("turn left 90 ... turn right 90")
    turn_clauses = [c for c in SPLIT_RE.split(command) if _has(r"turn|rotate", c)]
    n_turn = 0
    out = []
    for s in steps:
        sk = s.get("skill")
        if sk not in TRIGGERS:
            raise GuardRejected(f"I don't know how to \"{command.strip().rstrip('.!?')}\"")
        if sk in ("send", "report") and not wants_reply:
            continue                                     # rule 4: nobody asked
        if not _has(TRIGGERS[sk], command):                                # rule 1
            raise GuardRejected(f"I don't know how to \"{command.strip().rstrip('.!?')}\"")
        if sk == "matrix_text":
            if not ('"' in command or "'" in command or _has(DISPLAY_INTENT, command)):
                raise GuardRejected("I'm not sure that was meant for my screen")
            if not (_grounded_text(s.get("text", ""), command)
                    or (_has("bark|woof|speak", command) and "woof" in s.get("text", "").lower())):
                raise GuardRejected(f"I'd be making up \"{s.get('text')}\"")  # rule 3
        if sk == "send":
            if need_done_text and not s.get("text"):
                s["text"] = "I am done"
            t = s.get("text")
            if t and not _grounded_text(t, command):
                if _has("done|finished|complete", command) and "done" in t.lower():
                    s["text"] = "I am done"
                else:
                    raise GuardRejected(f"I'd be making up \"{t}\"")
            if s.get("topic") and s["topic"].lower() not in command.lower():
                raise GuardRejected(f"the command never mentions topic {s['topic']}")
        if sk == "report":
            what = [w for w in s.get("what", []) if _has(MEASURE_WORDS.get(w, "x^"), command)]
            if not what:
                if _has(DONE_WORDS, command):       # "let me know you're done" isn't a report
                    need_done_text = True
                    continue
                raise GuardRejected("the command doesn't ask for anything I can measure")
            s["what"] = what
        if sk == "turn" and isinstance(s.get("degrees"), (int, float)):     # rule 5
            where = turn_clauses[n_turn] if n_turn < len(turn_clauses) else command
            n_turn += 1
            right = _has(r"right|clockwise", where) and not _has("counter", where)
            left = _has(r"left|counter", where)
            if right and not left and s["degrees"] > 0:
                s["degrees"] = -s["degrees"]
            if left and not right and s["degrees"] < 0:
                s["degrees"] = -s["degrees"]
        if sk in ("spin", "wag"):                    # counts come from the user's words
            n, top = _count(command), (3 if sk == "spin" else 10)
            if n is not None:
                if n > top:
                    raise GuardRejected(f"{n} times is more than I'm allowed to (max {top})")
                s["times"] = n
            elif sk == "spin":
                s["times"] = 1
        if sk == "spin" and _has(r"right|clockwise", command) and not _has("counter", command):
            s["direction"] = "right"
        out.append(s)
    if not out:
        raise GuardRejected("nothing to do")
    # a "send" for a report needs the report: drop a lone report with no send after it
    # rule 2: every clause must be covered by some step's trigger words
    skills = {s["skill"] for s in out}
    for clause in SPLIT_RE.split(command):
        clause = clause.strip()
        if not clause or re.match(FILLER_CLAUSE, clause, I):
            continue
        if not any(_has(TRIGGERS[sk], clause) for sk in skills):
            raise GuardRejected(f"I don't know how to \"{clause}\"")
    return {"steps": out}


def cascade(command, llm_raw):
    """What Rover actually runs. Returns (plan, source):
      - the LLM's plan if it passes the guard          -> "llm"
      - else the rule parser's plan, if it has one     -> "rules"
      - else a refusal explaining why                  -> "guard"
    An LLM refusal is kept as is: the rules once took "write me a poem"
    as text to display, so they don't get to overrule a refusal."""
    import planner_rules
    from validator import PlanError, validate
    # "come here" is a heel, not a blind 2 s drive (the LLM sometimes picks
    # forward, and the guard can't tell them apart because "come" fits both).
    if _has(HEEL_INTENT, command) and not any(
            s.get("skill") == "heel" for s in (llm_raw or {}).get("steps", [])):
        rules = planner_rules.plan(command)
        if any(s.get("skill") == "heel" for s in rules.get("steps", [])):
            try:
                validate(rules)
                return check(command, rules), "rules"
            except (PlanError, GuardRejected):
                pass
    try:
        return check(command, llm_raw), "llm"
    except GuardRejected as e:
        why = str(e)
    if _has(UNSAFE, command):
        return {"refuse": why}, "guard"
    rules = planner_rules.plan(command)
    if "steps" in rules:
        try:
            validate(rules)
            return check(command, rules), "rules"   # the fallback gets checked too
        except (PlanError, GuardRejected):
            pass
    return {"refuse": why}, "guard"
