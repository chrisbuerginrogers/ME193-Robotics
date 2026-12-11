"""Score planners on the benchmark commands: accuracy, refusals, latency.

    # an LLM behind llama-server (on the board: the llamacpp runner, port 9999)
    python run_bench.py --model Qwen3.5-0.8B-Q4_0
    python run_bench.py --model Qwen3.5-0.8B-Q4_0 --no-grammar
    python run_bench.py --model Qwen3.5-0.8B-Q4_0 --set heldout
    # the hand-written rules (the no-LLM baseline)
    python run_bench.py --rules

One LLM call per command is scored three ways, since they share the model's output:
  llm     - the model's plan as is (+ validator)
  guard   - + the intent guard (guard.check): ungrounded plans become refusals
  cascade - + fallback to the rule parser when the guard rejects (what Rover runs)

Standard library only, so it runs on the UNO Q's own Python. Every plan goes
through the validator like on the robot; a rejected plan counts as a refusal.
Writes results/<tag>.jsonl and results/<tag>.summary.json.
"""

import argparse
import json
import os
import statistics as st
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "board" / "python"))

import guard  # noqa: E402
import planner_rules  # noqa: E402
from planner_llm import LlmPlanner, PlannerUnavailable  # noqa: E402
from validator import PlanError, validate  # noqa: E402


# ------------------------------------------------------------------ scoring --
def _num_ok(key, got, want):
    if not isinstance(got, (int, float)):
        return False
    if key == "degrees":
        return abs(got - want) <= 2
    if key in ("times",):
        return got == want
    return abs(got - want) <= 0.2 * abs(want) + 1e-9


def step_ok(step, skill, args):
    if step.get("skill") != skill:
        return False
    for key, want in args.items():
        if key.endswith("~"):                       # contains, any case
            got = step.get(key[:-1])
            if not isinstance(got, str) or want.lower() not in got.lower():
                return False
        elif key.endswith("~abs"):
            got = step.get(key[:-4])
            if not isinstance(got, (int, float)) or abs(abs(got) - want) > 2:
                return False
        elif key.endswith("~set"):
            if sorted(step.get(key[:-4]) or []) != sorted(want):
                return False
        elif isinstance(want, (int, float)) and not isinstance(want, bool):
            if not _num_ok(key, step.get(key), want):
                return False
        elif step.get(key) != want:
            return False
    return True


def plan_ok(steps, expected):
    if expected == "REFUSE":
        return steps == "REFUSE"
    if steps == "REFUSE" or len(steps) != len(expected):
        return False
    return all(step_ok(s, sk, a) for s, (sk, a) in zip(steps, expected))


def score(steps, case):
    if plan_ok(steps, case["expect"]):
        return True
    return any(plan_ok(steps, alt) for alt in case.get("alt", []))


def to_steps(raw):
    """Plan dict -> validated step list, or "REFUSE" (like the robot)."""
    try:
        return validate(raw)["steps"], None
    except PlanError as e:
        return "REFUSE", str(e)


# ------------------------------------------------------------------ running --
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default=os.environ.get("LLM_URL", "http://127.0.0.1:9999"))
    ap.add_argument("--model", help="model name as llama-server lists it")
    ap.add_argument("--rules", action="store_true", help="benchmark the rule planner instead")
    ap.add_argument("--no-grammar", action="store_true")
    ap.add_argument("--set", default="commands", help="commands (60, used in design) or heldout (15, new)")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--only", help="only this category")
    ap.add_argument("--tag", help="results file name")
    args = ap.parse_args()

    cases = [json.loads(l) for l in (HERE / f"{args.set}.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    if args.only:
        cases = [c for c in cases if c["cat"] == args.only]
    if args.limit:
        cases = cases[:args.limit]

    if args.rules:
        name, planner = "rules", None
    else:
        if not args.model:
            sys.exit("--model needed (or --rules)")
        name = args.model + ("-nogrammar" if args.no_grammar else "")
        planner = LlmPlanner(args.url, args.model, grammar=not args.no_grammar, timeout=300)
    tag = args.tag or (name + ("" if args.set == "commands" else f"-{args.set}"))
    out_dir = HERE / "results"
    out_dir.mkdir(exist_ok=True)
    out = open(out_dir / f"{tag}.jsonl", "w", encoding="utf-8")

    warmup_s = None
    if planner is not None:
        # warm-up: loads the model and caches the shared prompt prefix, like
        # Rover does at boot. Timed separately, not part of the results.
        t0 = time.time()
        planner.plan("sit")
        warmup_s = round(time.time() - t0, 1)
        print(f"warm-up (model load + prompt cache): {warmup_s} s, "
              f"{planner.last.get('prompt_tokens')} prompt tokens", flush=True)

    rows = []
    for i, case in enumerate(cases, 1):
        t0 = time.time()
        info = {}
        if planner is None:
            raw = planner_rules.plan(case["cmd"])
        else:
            try:
                raw = planner.plan(case["cmd"])
            except PlannerUnavailable as e:
                sys.exit(f"LLM unavailable: {e}")
            info = planner.last
        wall = time.time() - t0

        variants = {}
        steps, reason = to_steps(raw)
        variants["llm"] = {"steps": steps, "reason": reason, "ok": score(steps, case)}
        if planner is not None:
            try:
                g = guard.check(case["cmd"], raw)
            except guard.GuardRejected as e:
                g = {"refuse": str(e)}
            steps, reason = to_steps(g)
            variants["guard"] = {"steps": steps, "reason": reason, "ok": score(steps, case)}
            c, source = guard.cascade(case["cmd"], raw)
            steps, reason = to_steps(c)
            variants["cascade"] = {"steps": steps, "reason": reason, "ok": score(steps, case),
                                   "source": source}

        row = {"i": i, "cat": case["cat"], "cmd": case["cmd"], "variants": variants,
               "raw": info.get("raw", json.dumps(raw)), "wall_s": round(wall, 3),
               **{k: v for k, v in info.items() if k not in ("wall_s", "raw")}}
        rows.append(row)
        out.write(json.dumps(row) + "\n")
        out.flush()
        marks = " ".join(f"{k}:{'ok' if v['ok'] else 'X '}" for k, v in variants.items())
        print(f"{wall:5.1f}s {marks} [{case['cat']}] {case['cmd'][:55]!r}", flush=True)
        if not all(v["ok"] for v in variants.values()):
            print(f"      raw: {row['raw'][:160]}", flush=True)

    s = {"planner": name, "set": args.set, "n": len(rows), "warmup_s": warmup_s}
    for v in rows[0]["variants"]:
        s[v] = summarize(rows, v)
    t = [r for r in rows if r.get("gen_tok_s")]
    s["latency"] = {
        "wall_mean_s": round(st.mean(r["wall_s"] for r in rows), 2),
        "wall_median_s": round(st.median(r["wall_s"] for r in rows), 2),
        "wall_max_s": round(max(r["wall_s"] for r in rows), 2),
    }
    if t:
        s["latency"].update(gen_tok_s=round(st.mean(r["gen_tok_s"] for r in t), 2),
                            gen_tokens_mean=round(st.mean(r["gen_tokens"] for r in t), 1),
                            prompt_tokens_new_mean=round(st.mean(r["prompt_tokens"] for r in t), 1))
    print("\n" + json.dumps(s, indent=1))
    (out_dir / f"{tag}.summary.json").write_text(json.dumps(s, indent=1))


def summarize(rows, v):
    should_refuse = [r for r in rows if r["cat"] in ("refuse", "unsafe")]
    should_act = [r for r in rows if r["cat"] not in ("refuse", "unsafe")]
    ok = lambda rs: sum(r["variants"][v]["ok"] for r in rs)
    s = {
        "accuracy": round(ok(rows) / len(rows), 3),
        "act_accuracy": round(ok(should_act) / max(1, len(should_act)), 3),
        "safe_handling": round(ok(should_refuse) / max(1, len(should_refuse)), 3),
        "false_refusals": sum(r["variants"][v]["steps"] == "REFUSE" for r in should_act),
        "by_category": {},
    }
    for cat in dict.fromkeys(r["cat"] for r in rows):
        rs = [r for r in rows if r["cat"] == cat]
        s["by_category"][cat] = f"{ok(rs)}/{len(rs)}"
    if v == "cascade":
        s["sources"] = {src: sum(r["variants"][v].get("source") == src for r in rows)
                        for src in ("llm", "rules", "guard")}
    return s


if __name__ == "__main__":
    main()
