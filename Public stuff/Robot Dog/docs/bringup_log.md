# Bring-up measurements

Raw numbers from testing Rover, for the writeup. Newest at the bottom.

## 2026-12-07: first day on the real board

**IMU calibration (robot flat, still)**
| | Value |
|---|---|
| Gyro z zero offset | −0.40 to −0.43 °/s (removed at calibration; uncorrected it would drift about 25°/min) |
| Gyro noise at rest | 0.04 °/s |
| Accelerometer at rest | \|g\| ≈ 8.9 m/s² (reads ~9% low), ~7° tilt with the robot flat, so calibration now records "level" too |

**Motor directions:** left/right outputs were swapped, so `dir = 4`. Both motors spin forward for + commands.

**Minimum PWM (out of 255)**
| | Left starts at | Right starts at |
|---|---|---|
| Wheels in the air | ≤ 20 | ~50 |
| On the floor (robot moving) | ≤ 50 | ≤ 50 |
Chose `min_pwm = 60` for margin.

**Driving straight, 2 s at 50% speed**
| Command | Steering | Heading change |
|---|---|---|
| `!raw 50 50 2000` | none | +12.2° (curves left: right wheel stronger on the floor) |
| `!drive 50 2000` | gyro heading hold (Kp 1.5, Kd 0.08) | −2.4° |
The heading hold cut the drift about 5×. The −2.4° was mostly the front caster catching in a floor crack, so the heading hold itself is better than that.

**90° turns in place (smooth table), gyro-measured**
| Tolerance | Direction | Turns | Results | Mean \|error\| |
|---|---|---|---|---|
| 3.0° | left | 5 | 88.0, 88.4, 88.7, 88.3, 87.9 | 1.75° (always short) |
| 1.5° | left | 3 | 90.5, 89.7, 89.7 | 0.36° |
| 1.5° | right | 3 | −89.4, −89.5, −89.1 | 0.70° |
With the 3° tolerance the controller stopped as soon as it was "close enough", so every turn was short. 1.5° fixed that without any oscillation. These are the gyro's own readings; whether the gyro's scale is right is checked separately (spin 360° and see if it ends facing the same way).

**Gyro scale check:** one 360° spin read 359.4°, and by eye it ended facing the same way it started. The gyro's scale is right, so no correction factor is needed.

**Distance (floor, speed 60, heading hold):** 2 s drive went about 60 cm with a 1.4° heading change, so `CM_PER_SECOND = 30`.

**First LLM runs on the robot (Qwen3.5-0.8B + guard):** "spin twice, then tell me your heading" replied 358° after 720°. "turn right 90 degrees and then tell me your yaw" went 358° → 269°. With the wheels propped up, the same commands correctly reported "got stuck" after 0.8 s.

**Gyro calibrated while being carried:** after one restart the gyro read 21 °/s while sitting still (yaw drifted to 5385°), so every turn timed out. Fix: Rover now recalibrates on its own when it's idle and untouched but the gyro reads more than 3 °/s for 4 s.

**Reflex tests on the floor (2026-12-07)**
| Test | Result |
|---|---|
| Lifted level while driving | Old rule (tilt > 40° only) missed it, so the wheels kept spinning in the air. New rules: tilt > 70° (flip it like a drone) or heading pulled > 75° off while driving straight (lift + turn 90°) → stop. In practice the jolt of a quick lift also trips the bump reflex (8.4 m/s²), which we kept as extra safety. |
| Drove into a wall at 40% | Bump at 10.25 m/s² (threshold 8.0), motors stopped, "OUCH" on the matrix |
| Killed the Python container 1 s into a 4 s drive | The Arduino's watchdog stopped the motors after ~2 s total (0.8 s timeout), with no help from Linux |

**Tail servo (MG995 on the Maker Drive's 5VO):** centred with `!tail 90`, horn fitted straight back. A test wag (4 swings, ±25°, 400 ms period) was even, smooth and re-centred. No twitching, so 5VO is powering it fine.

**Tail reflex:** the "pat → wag" reflex fired whenever the robot was handled (a 2 m/s² jolt threshold). Petting is now off during bring-up, and a pat only counts with no handling in the last 3 s.
