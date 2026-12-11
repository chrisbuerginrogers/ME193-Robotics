# Rover demo cheat sheet

## Before class
1. **Charge the battery pack fully.** Heel (camera + detector + motors) is the heaviest load; a low pack reboots the board.
2. Power Rover on **sitting flat and still**. It boots straight into the Robot Dog app and calibrates the IMU.
3. Wait **~3 minutes** for the LLM to warm up. Check with `status`: the reply should end with **"Brain: llm:Qwen3.5-0.8B-Q4_0"**. Before that, Rover still works, using the rule planner.
4. Commands take **~10 s** (the LLM "thinking"). The thinking face and the `/status` topic show it's working.

## Sending commands
From the laptop (`robot-dog/tools`):
```powershell
python mqtt_cli.py --watch fred ME193/q/fred
```
Type commands, one per line. Replies and status print as they arrive. Topic: `ME193/q/courtland/cmd`.

## Commands that show it off
| Command | What happens |
|---|---|
| `Type "Hi" on the LED matrix and then send back on MQTT on topic fred message "I am done"` | The professor's example: "Hi" on the face, "I am done" on `fred` and `ME193/q/fred` |
| `write Hi on the LED matrix and then tell me over MQTT that it is done` | The second example: reply on `ME193/q/courtland` |
| `status` (or post anything to `ME193/q/courtland/status`) | Online, what it's doing, heading, which brain |
| `spin twice and then tell me your heading` | Two closed-loop 360° spins, replies with yaw |
| `turn right 90 degrees and then tell me your yaw` | Accurate within about 1° |
| `show a heart and wag your tail` | Heart face + tail wag |
| `play dead` / `chase your tail` / `do a little wiggle` | Tricks |
| `come here` / `heel` | Finds you with the camera and walks up to you (needs a charged battery; test before class) |
| `what is the capital of France?` / `make me a coffee` | **Refuses** with a confused head tilt and lists what it can do |
| `stop` | Instant stop, bypasses the LLM |

## Things to point out
- **Knows its limits:** it refuses instead of making things up (the intent guard checks every LLM plan against your actual words).
- **Reflexes on the Arduino:** pick it up and turn it 90°, tip it, or bump a wall, and the motors stop with no help from Linux. Kill the Python side and the watchdog stops it in 0.8 s.
- **Pat it on the head** while it's idle: heart face + tail wag.
- **Offline:** the LLM runs on the board. Only MQTT needs the network.
