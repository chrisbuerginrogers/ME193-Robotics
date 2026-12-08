"""Stage 2/3 planner: a small LLM running on the board (llama.cpp).

The LLM's only job is translation: plain English -> a plan of skill calls,
the same JSON the rule planner makes. It never moves a motor; the validator
still checks everything it says.

Two tricks make a sub-1B model reliable enough:
  1. A JSON schema built from skills.SKILLS. llama.cpp turns it into a
     grammar, so while generating, every token that would break the schema
     is impossible. The model can only output valid skills with valid
     argument types, or {"refuse": "..."}. ("grammar" = Kat's stage 3)
  2. A short system prompt with worked examples, identical for every call,
     so llama-server can reuse its cached prefix and only process the new
     command.

Uses only the standard library, so the same file runs in the app, on the
board's host Python for benchmarks, and on a laptop.
"""

import json
import time
import urllib.error
import urllib.request

import config
from skills import REPORTABLE, REQUIRED, SKILLS

# ------------------------------------------------------------------ schema --


def _arg_schema(spec):
    kind = spec[0]
    if kind == "str":
        return {"type": "string", "maxLength": spec[1]}
    if kind == "int":
        return {"type": "integer", "minimum": spec[1], "maximum": spec[2]}
    if kind == "float":
        return {"type": "number"}          # range is clamped by the validator
    if kind == "enum":
        return {"type": "string", "enum": list(spec[1])}
    if kind == "topic":
        return {"type": "string", "maxLength": 100}
    if kind == "list":
        return {"type": "array", "items": {"type": "string", "enum": list(spec[1])},
                "minItems": 1, "maxItems": len(spec[1])}
    raise ValueError(kind)


def plan_schema(max_steps=None):
    """{"steps": [one of the skills...]} or {"refuse": "..."}"""
    steps = []
    for name, spec in SKILLS.items():
        props = {"skill": {"const": name}}
        required = ["skill"]
        for arg, (aspec, default) in spec["args"].items():
            props[arg] = _arg_schema(aspec)
            if default is REQUIRED:
                required.append(arg)
        steps.append({"type": "object", "properties": props, "required": required,
                      "additionalProperties": False})
    return {"oneOf": [
        {"type": "object",
         "properties": {"steps": {"type": "array", "items": {"oneOf": steps},
                                  "minItems": 1, "maxItems": max_steps or config.MAX_STEPS}},
         "required": ["steps"], "additionalProperties": False},
        {"type": "object",
         "properties": {"refuse": {"type": "string", "maxLength": 160}},
         "required": ["refuse"], "additionalProperties": False},
    ]}


# ------------------------------------------------------------------ prompt --


def _skill_lines():
    """One line per skill. Written as plain words, not placeholder symbols:
    a 0.5B model copied a "topic?" placeholder straight into its output."""
    out = []
    for name, spec in SKILLS.items():
        args = []
        for arg, (aspec, default) in spec["args"].items():
            kind = aspec[0]
            if kind == "enum":
                t = "one of " + "/".join(aspec[1])
            elif kind == "list":
                t = "list from " + "/".join(aspec[1])
            elif kind == "int":
                t = f"whole number {aspec[1]}-{aspec[2]}"
            elif kind == "float":
                t = "number"
            elif kind == "topic":
                t = "MQTT topic"
            else:
                t = "text"
            args.append(f"{arg} ({t}{', required' if default is REQUIRED else ', optional'})")
        out.append(f"- {name}: {spec['desc']}." + (f" Args: {'; '.join(args)}." if args else ""))
    return "\n".join(out)


def _compact(obj):
    return json.dumps(obj, separators=(",", ":"))


SYSTEM_PROMPT = f"""You are the planner inside {config.DOG_NAME}, a small two-wheeled robot dog with an 8x13 LED matrix face and a tail.
Turn the user's command into JSON: {{"steps":[...]}}, one step for each thing the user asks for, using ONLY these skills:
{_skill_lines()}

Rules:
- One step per action the user asks for, in the order they say them. Never add extra steps.
- Most commands need NO "send". Use "send" ONLY when the user asks to be told, sent, replied to or messaged.
- Copy text to show or send EXACTLY as the user wrote it. Copy topic names exactly. Never invent text or answers.
- To report a value: "report" first, then "send" with no text.
- "tell me it's done" / "let me know when finished" -> send with text "I am done".
- turn: positive degrees = left, negative = right. "turn around" = 180.
- forward/back take seconds; 1 second is about {config.CM_PER_SECOND:g} cm.
- Refuse if ANY part is not one of the skills above: other actions (fetch, jump, open, carry...), \
general questions, values not in the report list (battery, temperature...), or unsafe requests. \
Output only {{"refuse": "<short reason>"}}.
"""

# Deliberately NOT the benchmark commands. Mostly without "send", since the
# first version (3 of 4 examples ending in a send) taught the model to add
# one to everything.
EXAMPLES = [
    ("wag your tail twice", {"steps": [{"skill": "wag", "times": 2}]}),
    ('show "Woof" on your face then spin left',
     {"steps": [{"skill": "matrix_text", "text": "Woof"}, {"skill": "spin", "direction": "left"}]}),
    ("turn right 60 degrees and go forward 2 seconds",
     {"steps": [{"skill": "turn", "degrees": -60}, {"skill": "forward", "seconds": 2}]}),
    ("look excited", {"steps": [{"skill": "face", "name": "excited"}]}),
    ("Rover, heel!", {"steps": [{"skill": "heel"}]}),
    ('type "Go" on the matrix then send back on topic bob message "ok"',
     {"steps": [{"skill": "matrix_text", "text": "Go"},
                {"skill": "send", "topic": "bob", "text": "ok"}]}),
    ("spin once and tell me your heading",
     {"steps": [{"skill": "spin", "times": 1}, {"skill": "report", "what": ["yaw"]},
                {"skill": "send"}]}),
    ("how tall is the Eiffel tower?", {"refuse": "I only know dog tricks, not trivia."}),
    ("sit and then bring me my slippers", {"refuse": "I can't carry things."}),
    ("what's the air pressure?", {"refuse": "I can't measure air pressure."}),
]


def build_messages(command):
    msgs = [{"role": "system", "content": SYSTEM_PROMPT}]
    for user, plan in EXAMPLES:
        msgs.append({"role": "user", "content": user})
        msgs.append({"role": "assistant", "content": _compact(plan)})
    msgs.append({"role": "user", "content": command})
    return msgs


# ------------------------------------------------------------------ client --


class LlmPlanner:
    # 80 tokens is ~2x the longest real plan. A confused model once rambled
    # 103 tokens (26 s) before the guard threw it out; a cap makes it fail fast.
    def __init__(self, base_url, model, grammar=True, timeout=60, max_tokens=60):
        self.url = base_url.rstrip("/") + "/v1/chat/completions"
        self.model = model
        self.grammar = grammar
        self.timeout = timeout
        self.max_tokens = max_tokens
        self.schema = plan_schema()
        self.last = {}              # timings + raw text of the last call

    def plan(self, command):
        body = {
            "model": self.model,
            "messages": build_messages(command),
            "temperature": 0,
            "max_tokens": self.max_tokens,
            "cache_prompt": True,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        if self.grammar:
            body["response_format"] = {"type": "json_schema",
                                       "json_schema": {"name": "plan", "schema": self.schema}}
        req = urllib.request.Request(self.url, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                resp = json.loads(r.read())
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            self.last = {"error": str(e), "wall_s": time.time() - t0}
            raise PlannerUnavailable(str(e))
        text = resp["choices"][0]["message"]["content"] or ""
        t = resp.get("timings", {})
        self.last = {
            "raw": text,
            "wall_s": time.time() - t0,
            "prompt_tokens": t.get("prompt_n"),
            "prompt_ms": t.get("prompt_ms"),
            "gen_tokens": t.get("predicted_n"),
            "gen_ms": t.get("predicted_ms"),
            "gen_tok_s": t.get("predicted_per_second"),
            "cached_tokens": t.get("cache_n"),
        }
        return parse_plan(text)


class PlannerUnavailable(Exception):
    pass


def parse_plan(text):
    """The model's text -> plan dict. Without a grammar the model may wrap
    the JSON in prose or code fences, so grab the outermost {...}."""
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    a, b = text.find("{"), text.rfind("}")
    if a >= 0 and b > a:
        try:
            return json.loads(text[a:b + 1])
        except json.JSONDecodeError:
            pass
    return {"refuse": "I got confused by that command."}


if __name__ == "__main__":
    # print the prompt + schema (for the writeup / debugging)
    print(SYSTEM_PROMPT)
    print(json.dumps(plan_schema(), indent=1)[:3000])
