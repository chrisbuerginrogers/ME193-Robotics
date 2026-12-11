# 🐕 Robot Dog

A two-wheeled robot dog on an Arduino UNO Q that takes plain-English commands over MQTT, turns them into tricks, and reports back. The goal is a small LLM running **on the board, offline** as the dog's brain.

ME-193, Tufts, Fall 2026: Courtland Doyle

## Status
| Stage | What | State |
|---|---|---|
| 0 | Sketch: motors, IMU/yaw, turns, reflexes, tail, matrix | ✅ Running on the robot. Bring-up numbers in `docs/bringup_log.md` |
| 1 | MQTT + rule-based planner (no model) | ✅ |
| 2 | LLM running on the board | ✅ Qwen3.5-0.8B (Q4_0) via Arduino's `arduino:llm` brick (llama.cpp) |
| 3 | Grammar-constrained planning + model comparison | ✅ JSON-schema grammar, intent guard, rules fallback. Benchmark in `tools/bench/` |
| 4 | Tricks + personality | ✅ Tricks, faces, tail, reflex reactions |
| 5 | Camera skills | In progress: heel (find a person and approach) |
| 6 | Polish | Rover is the default boot app, the LLM warms up at boot, and the gyro self-recalibrates |

**Model comparison (60 benchmark commands / 15 held-out commands, on the UNO Q):**
| Planner | 60 set | Held-out | Median latency |
|---|---|---|---|
| Rules only | 83% | 67% | 0 s |
| Qwen3.5-0.8B + guard + fallback | 93% | 80% (93% after fixes) | 6.2 s |
| Gemma-3-1B + guard + fallback | 77% | 80% | 4.9 s |
| Qwen2.5-0.5B + guard + fallback | 78% | 87% | 3.8 s |
Same commands, LLM output alone (no guard): Qwen3.5 62%, Gemma 47%, Qwen2.5 35%.

## How it works
```
MQTT ME193/q/courtland/cmd
  -> fast path: "stop", "status", "!debug"        (no planner, instant)
  -> planner (rules now, LLM later) -> {"steps": [...]} or {"refuse": "..."}
  -> validator: known skills only, clamped numbers, safe topics, <= 8 steps / 60 s
  -> executor: runs skills one by one; replies over MQTT when asked
                         |  Bridge (+ heartbeat every 0.2 s)
sketch.ino: motors, IMU at 100 Hz, yaw PD turns, heading hold, reflexes, tail, matrix
```
- **Linux side** (`board/python/`): MQTT, planning, skills, status, LED text and faces.
- **Arduino side** (`board/sketch/sketch.ino`): everything fast or safety-related. The reflexes (tipped, free-fall, bump, stuck turn, watchdog) stop the motors without waiting for Linux.

### Topics
| Topic | Direction | What |
|---|---|---|
| `ME193/q/courtland/cmd` | in | Commands. `status` or `/status` here gets a one-line status reply. |
| `ME193/q/courtland/status` | out (retained) + in | JSON: online, idle/busy, current step, last result, heading. Goes `online: false` automatically if Rover drops off. Posting any non-JSON message here makes Rover refresh it and answer in words. |
| `ME193/q/courtland` | out | Replies when the command doesn't name a topic |
| any topic the command names | out | "...send back on topic fred..." publishes to **both** `fred` and `ME193/q/fred`, since the spec doesn't say which it means. Set `BARE_TOPIC_PREFIX = ""` in `config.py` to send only to `fred`. |

## Wiring
| From | To |
|---|---|
| Maker Drive M1A / M1B | D5 / D6 (left motor) |
| Maker Drive M2A / M2B | D9 / D10 (right motor) |
| Maker Drive GND | UNO Q GND |
| Maker Drive VB+ / VB– | Spliced USB cable (switched) from the battery pack's splitter |
| MPU6050 VCC / GND / SDA / SCL | 3.3V / GND / SDA / SCL (next to AREF) |
| MPU6050 orientation | Flat, X arrow forward. Upside down is auto-detected. |
| Tail servo yellow / red / brown | D3 / Maker Drive 5VO / Maker Drive GND |

## Laptop testing (no robot needed)
```powershell
cd robot-dog\board\python
python main.py --sim --stdin        # fake robot, type commands here
python main.py --sim                # fake robot on the real MQTT broker
cd ..\..\tools
python mqtt_cli.py "spin twice then tell me your yaw"
python mqtt_cli.py --watch fred     # interactive; also shows topic "fred"
python test_planner.py              # parser + validator tests
```
Needs `pip install paho-mqtt numpy`.

## Stage 0: bring-up on the robot
Do these in order, with the **wheels off the ground** for steps 1–3. Send each command with `mqtt_cli.py`. Every `!` command replies `ok` or prints help.

1. **Boot with the robot still.** The sketch spends 1.5 s at startup learning the gyro's zero point. `!state` should show `"imu_ok": true` and a `calibration` entry with `"moved": false`. If it says moved, keep it still and send `!cal`.
2. **Motor directions.** `!raw 60 0 1000` should spin the **left** wheel **forward**, and `!raw 0 60 1000` the **right** wheel forward.
   - A wheel going backward: swap that motor's wires, or use `!param dir 1` (flip left), `2` (flip right), `3` (both).
   - The wrong wheel moves: `!param dir 4` (swap sides, combine by adding: 5, 6, 7).
3. **Minimum PWM.** Try `!param min_pwm 70`, then `!raw 1 1 1500` (1% = the minimum). Raise min_pwm until both wheels *just* turn reliably on the floor.
4. **Turning (on the floor).** `!turn 90`, then `!state`. Yaw should read about 90. Repeat 10× and record the error for the writeup. If it overshoots or wobbles, lower `turn_kp` (default 200) or raise `turn_kd` (default 15). If it stops short, raise `turn_kp`.
5. **Driving straight.** `!drive 60 3000`. If it curves, the heading hold should correct it. If one side is clearly weaker, adjust `!param right_trim 95` (or 105).
6. **Distance calibration.** `!drive 60 2000` on the classroom floor and measure the distance. Set `CM_PER_SECOND` in `config.py` to cm ÷ 2.
7. **Reflexes.**
   - Lift it while it drives (`!drive 40 5000`): the motors should stop and reply with a reflex event.
   - Drive it gently into a wall: it should report a bump. If bumps never trigger, lower `bump` (default 80 = 8.0 m/s²). If it false-triggers, raise it.
   - Stop the Python app while it drives: the watchdog should stop it within 0.8 s.
8. **Tail.** Remove the tail horn first. `!tail 90` centres it, then fit the horn straight back. `!tail wag 4` wags. If the centre is off, `!param tail_center 1450` (or similar).
9. **The professor's command:** `Type "Hi" on the LED matrix and then send back on MQTT on topic fred message "I am done"`.

Tuned parameters reset on reboot. Once good values are found, copy them into `param[]` in `sketch.ino`.

## Commands it understands (stage 1, rule-based)
`type/write X on the matrix` · `send back on topic T message "M"` · `tell me your yaw / pitch / roll / heading / uptime` · `spin [twice] [right]` · `turn left/right N degrees` · `turn around` · `go forward N seconds / cm` · `back up` · `sit` · `wag [N times]` · `wiggle` · `head tilt` · `play dead` · `chase your tail` · `bark` · `show a happy/sad/heart face` · `wait N seconds` · `stop` · `status`

It refuses anything else, with a head tilt and a list of what it can do.
