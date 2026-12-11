"""Checks a plan before anything moves.

Whatever produced the plan (rule parser or LLM), only this decides what runs:
unknown skills, bad arguments, unsafe topics or plans that are too long are
refused, and numbers are clamped into safe ranges. This is the safety net
that lets the dog "know its limits".
"""

import re

import config
from skills import REQUIRED, SKILLS, estimate_seconds

TOPIC_RE = re.compile(r"^[A-Za-z0-9_\-./]{1,100}$")


class PlanError(Exception):
    pass


def _check_arg(skill, name, spec, value):
    kind = spec[0]
    if kind == "str":
        if not isinstance(value, str) or not value.strip():
            raise PlanError(f"{skill}: '{name}' must be some text")
        return value.strip()[:spec[1]]
    if kind in ("float", "int"):
        try:
            v = float(value)
        except (TypeError, ValueError):
            raise PlanError(f"{skill}: '{name}' must be a number")
        if v != v:   # NaN
            raise PlanError(f"{skill}: '{name}' must be a number")
        v = min(max(v, spec[1]), spec[2])   # clamp: "go 50 m/s" becomes the max
        return int(round(v)) if kind == "int" else v
    if kind == "enum":
        v = str(value).lower().strip()
        if v not in spec[1]:
            raise PlanError(f"{skill}: '{value}' isn't one of {', '.join(spec[1])}")
        return v
    if kind == "list":
        items = value if isinstance(value, list) else [value]
        out = []
        for it in items:
            it = str(it).lower().strip()
            if it not in spec[1]:
                raise PlanError(f"I can't measure '{it}'. I can report: {', '.join(spec[1])}")
            out.append(it)
        if not out:
            raise PlanError(f"{skill}: nothing to report")
        return out
    if kind == "topic":
        t = str(value).strip()
        if not TOPIC_RE.match(t) or "#" in t or "+" in t:
            raise PlanError(f"'{t}' isn't a topic I'm allowed to publish to")
        if t == config.CMD_TOPIC or t.endswith("/cmd"):
            raise PlanError("I won't send messages to a command topic (that could loop)")
        return t
    raise PlanError(f"bad spec for {skill}.{name}")


def validate(plan):
    """Returns a clean plan {"steps": [...]} or raises PlanError."""
    if not isinstance(plan, dict):
        raise PlanError("plan isn't an object")
    if "refuse" in plan:
        raise PlanError(str(plan["refuse"]) or "I can't do that")
    steps = plan.get("steps")
    if not isinstance(steps, list) or not steps:
        raise PlanError("there's nothing in the plan")
    if len(steps) > config.MAX_STEPS:
        raise PlanError(f"that's more than {config.MAX_STEPS} steps; try a shorter command")

    clean = []
    for step in steps:
        if not isinstance(step, dict) or "skill" not in step:
            raise PlanError("a step has no skill")
        name = str(step["skill"]).lower().strip()
        if name not in SKILLS:
            raise PlanError(f"I don't know how to '{name}'")
        out = {"skill": name}
        for arg, (spec, default) in SKILLS[name]["args"].items():
            if arg in step and step[arg] is not None:
                out[arg] = _check_arg(name, arg, spec, step[arg])
            elif default is REQUIRED:
                raise PlanError(f"{name} needs a '{arg}'")
            elif default is not None:
                out[arg] = default
        clean.append(out)

    total = sum(estimate_seconds(s) for s in clean)
    if total > config.MAX_PLAN_SECONDS:
        raise PlanError(f"that would take about {total:.0f} s; my limit is "
                        f"{config.MAX_PLAN_SECONDS} s")
    return {"steps": clean}
