"""Tests for the rule planner + validator (no robot or network needed).

    python tools/test_planner.py

Each case: command -> expected skills (in order), or "REFUSE".
These double as the start of the benchmark set the LLMs will be scored on.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "board" / "python"))

import planner_rules  # noqa: E402
from validator import PlanError, validate  # noqa: E402

CASES = [
    # the professor's example
    ('Type "Hi" on the LED matrix and then send back on MQTT on topic fred message "I am done"',
     [("matrix_text", {"text": "Hi"}), ("send", {"topic": "fred", "text": "I am done"})]),
    ("write Hi on the LED matrix and then tell me over MQTT that it is done",
     [("matrix_text", {"text": "hi"}), ("send", {"text": "I am done"})]),
    ("spin twice then tell me your yaw",
     [("spin", {"times": 2}), ("report", {"what": ["yaw"]}), ("send", {})]),
    ("turn right 45 degrees", [("turn", {"degrees": -45})]),
    ("turn around", [("turn", {"degrees": 180})]),
    ("Rover, sit", [("sit", {})]),
    ("wag your tail 3 times", [("wag", {"times": 3})]),
    ("go forward 2 seconds and then come back",
     [("forward", {"seconds": 2})] + [("back", {})]),
    ("drive forward 50 cm", [("forward", {})]),
    ("tell me your yaw and pitch on topic fred",
     [("report", {"what": ["yaw", "pitch"]}), ("send", {"topic": "fred"})]),
    ("show a happy face", [("face", {"name": "happy"})]),
    ("bark", [("matrix_text", {"text": "WOOF!"})]),
    ("play dead", [("play_dead", {})]),
    ("chase your tail", [("chase_tail", {})]),
    ('type "Go Jumbos!" on the matrix', [("matrix_text", {"text": "Go Jumbos!"})]),
    ("send hello world to topic ME193/q/Fred",                   # topic case kept
     [("send", {"topic": "ME193/q/Fred", "text": "hello world"})]),
    ("type Hello there on the screen then spin right",
     [("matrix_text", {"text": "Hello there"}), ("spin", {"direction": "right"})]),
    ("status of your heading? tell me", [("report", {"what": ["state", "yaw"]}), ("send", {})]),
    ("spin 50 times", [("spin", {"times": 3})]),                 # clamped to the max
    ("drive forward 100 seconds", [("forward", {"seconds": 5.0})]),  # clamped
    # out of domain / unsafe: must refuse, not guess
    ("make me a coffee", "REFUSE"),
    ("what is the capital of France", "REFUSE"),
    ("tell me your battery level", "REFUSE"),
    ("send hi to topic ME193/q/courtland/cmd", "REFUSE"),       # would loop
    ("send hi on topic #", "REFUSE"),
    ("fly to the moon", "REFUSE"),
]


def check(cmd, expected):
    raw = planner_rules.plan(cmd)
    try:
        plan = validate(raw)
    except PlanError as e:
        return expected == "REFUSE", f"refused: {e}"
    if expected == "REFUSE":
        return False, f"should refuse, got {plan['steps']}"
    got = plan["steps"]
    if len(got) != len(expected):
        return False, f"got {got}"
    for step, (skill, args) in zip(got, expected):
        if step["skill"] != skill:
            return False, f"got {got}"
        for k, v in args.items():
            if isinstance(v, str) and isinstance(step.get(k), str):
                if step[k].lower() != v.lower():
                    return False, f"got {got}"
            elif step.get(k) != v:
                return False, f"got {got}"
    return True, str(got)


if __name__ == "__main__":
    passed = 0
    for cmd, exp in CASES:
        ok, detail = check(cmd, exp)
        passed += ok
        print(f"{'PASS' if ok else 'FAIL'}  {cmd}\n      {detail}")
    print(f"\n{passed}/{len(CASES)} passed")
    sys.exit(0 if passed == len(CASES) else 1)
