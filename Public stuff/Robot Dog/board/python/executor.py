"""Runs a validated plan one step at a time, from the main loop.

tick() advances the current skill's generator by one step. A failure (a
reflex, getting stuck) aborts the rest of the plan, and if the command asked
for a reply, the reply says what went wrong instead of claiming "done".
"""

import time

from skills import RUNNERS, SkillFailed


class Executor:
    def __init__(self, ctx, log=print):
        self.ctx = ctx
        self.log = log
        self.command = None
        self.steps = []
        self.index = 0
        self.gen = None
        self.started = 0.0
        self.last_outcome = None   # ("done" | "failed" | "cancelled", detail)

    @property
    def busy(self):
        return self.command is not None

    def start(self, command, plan):
        self.command = command
        self.steps = plan["steps"]
        self.index = 0
        self.gen = None
        self.started = time.time()
        self.ctx.measured = {}
        self.ctx.sent_any = False
        self.wants_reply = any(s["skill"] == "send" for s in self.steps)
        self.reply_topic = next((s.get("topic") for s in self.steps if s["skill"] == "send"), None)
        self.log(f"plan for {command!r}: {self.steps}")

    def doing(self):
        if not self.busy:
            return ""
        if self.index >= len(self.steps):
            return "finishing"
        s = self.steps[self.index]
        args = ", ".join(f"{k}={v}" for k, v in s.items() if k != "skill")
        return f"{s['skill']}({args}) [step {self.index + 1}/{len(self.steps)}]"

    def cancel(self, why="cancelled"):
        if not self.busy:
            return
        self.log(f"cancelled {self.command!r}: {why}")
        self.ctx.robot.stop()
        self._finish("cancelled", why)

    def tick(self):
        if not self.busy:
            return
        self.ctx.doing = self.doing()
        try:
            if self.gen is None:
                step = dict(self.steps[self.index])
                name = step.pop("skill")
                self.gen = RUNNERS[name](self.ctx, **step)
            next(self.gen)
        except StopIteration:
            self.gen = None
            self.index += 1
            if self.index >= len(self.steps):
                self._happy_wag()
                self._finish("done", f"{len(self.steps)} steps in {time.time() - self.started:.1f} s")
        except SkillFailed as e:
            self.gen = None
            self.ctx.robot.stop()
            self.ctx.display.show_face("startled")
            if self.wants_reply and not self.ctx.sent_any:
                from skills import resolve_topic
                for t in resolve_topic(self.reply_topic):
                    self.ctx.publish(t, f"I couldn't finish: {e}.")
            self._finish("failed", str(e))

    # finishing a command earns a little wag, unless the command already ended
    # with one (wag, heel), is playing dead, or is internal like "(confused head tilt)"
    NO_WAG_AFTER = ("wag", "heel", "play_dead")

    def _happy_wag(self):
        if self.command.startswith("(") or not self.steps:
            return
        if self.steps[-1]["skill"] in self.NO_WAG_AFTER:
            return
        moves = [s["skill"] for s in self.steps if s["skill"] not in ("send", "report", "face", "matrix_text")]
        if moves and moves[-1] in self.NO_WAG_AFTER:
            return
        try:
            self.ctx.robot.tail_wag(3, 20, 350)   # same cycle as the pet wag
        except Exception as e:
            self.log(f"wag failed: {e}")

    def _finish(self, outcome, detail):
        self.log(f"{outcome}: {self.command!r} ({detail})")
        self.last_outcome = (outcome, self.command, detail, time.time())
        self.command = None
        self.steps = []
        self.gen = None
        self.ctx.doing = ""
