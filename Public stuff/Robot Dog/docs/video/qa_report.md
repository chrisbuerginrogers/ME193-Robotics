# QA report

## rover_system_1min.mp4

- ffprobe duration: **63.10 s** (allowed 55–65 s) PASS; h264 1920x1080 yuv420p 30/1 fps, streams: video only
- rendered frames: caption regions change by exactly 0 while they must be still (table below). After H.264 decoding (1893 frames), comparing consecutive frames inside those regions: 0.0091% of pixels move by more than 4/255; the single worst pixel per frame is <= 18/255 in 99% of region checks (absolute worst 60/255; about 55 frames have a pixel jump above 20/255). Text is never re-drawn; these are H.264 compression differences only.
- max words on screen at once, per scene: Title 13, Hardware 15, MQTT command 14, On-board LLM 15, Guard 14, Executor + reflexes 15, Heel 15, Reply 13, End card 11

| Scene | Caption | Words | Required s | Actual still s | Changed frames | OK |
|---|---|---|---|---|---|---|
| Title | Rover: a robot dog with an offline LLM brain | 9 | 5.1 | 5.20 | 0 | PASS |
| Title | ME-193 · Tufts · Fall 2026 | 4 | 3.1 | 5.20 | 0 | PASS |
| Hardware | tail servo | 2 | 3.0 | 6.40 | 0 | PASS |
| Hardware | IMU | 1 | 3.0 | 6.00 | 0 | PASS |
| Hardware | LED face | 2 | 3.0 | 5.60 | 0 | PASS |
| Hardware | camera | 1 | 3.0 | 5.20 | 0 | PASS |
| Hardware | wheels + caster | 2 | 3.0 | 4.80 | 0 | PASS |
| Hardware | Arduino UNO Q | 3 | 3.0 | 4.13 | 0 | PASS |
| Hardware | Linux side | 2 | 3.0 | 3.73 | 0 | PASS |
| Hardware | Microcontroller side | 2 | 3.0 | 3.33 | 0 | PASS |
| MQTT command | spin twice and then tell me your heading | 8 | 4.7 | 5.80 | 0 | PASS |
| MQTT command | test.mosquitto.org | 1 | 3.0 | 5.80 | 0 | PASS |
| MQTT command | Commands arrive over MQTT | 4 | 3.1 | 5.80 | 0 | PASS |
| MQTT command | ME193/q/courtland/cmd | 1 | 3.0 | 3.53 | 0 | PASS |
| On-board LLM | spin twice and then tell me your heading | 8 | 4.7 | 4.80 | 0 | PASS |
| On-board LLM | Qwen3.5-0.8B offline LLM | 3 | 3.0 | 9.20 | 0 | PASS |
| On-board LLM | spin, times: 2 | 3 | 3.0 | 3.60 | 0 | PASS |
| On-board LLM | A JSON plan of skills | 5 | 3.5 | 3.60 | 0 | PASS |
| On-board LLM | report, what: yaw | 3 | 3.0 | 3.33 | 0 | PASS |
| On-board LLM | send | 1 | 3.0 | 3.07 | 0 | PASS |
| Guard | what is the capital of France? | 6 | 3.9 | 6.80 | 0 | PASS |
| Guard | LLM: show “Paris” | 3 | 3.0 | 6.40 | 0 | PASS |
| Guard | Guard | 1 | 3.0 | 5.47 | 0 | PASS |
| Guard | Refused. Confused head tilt. | 4 | 3.1 | 3.47 | 0 | PASS |
| Executor + reflexes | Executor | 1 | 3.0 | 8.80 | 0 | PASS |
| Executor + reflexes | Bridge | 1 | 3.0 | 8.80 | 0 | PASS |
| Executor + reflexes | Microcontroller | 1 | 3.0 | 8.80 | 0 | PASS |
| Executor + reflexes | motors | 1 | 3.0 | 8.40 | 0 | PASS |
| Executor + reflexes | tail | 1 | 3.0 | 8.00 | 0 | PASS |
| Executor + reflexes | face | 1 | 3.0 | 7.60 | 0 | PASS |
| Executor + reflexes | Reflexes (no Linux needed) | 4 | 3.1 | 4.80 | 0 | PASS |
| Executor + reflexes | lift + twist | 2 | 3.0 | 4.53 | 0 | PASS |
| Executor + reflexes | bump | 1 | 3.0 | 4.27 | 0 | PASS |
| Executor + reflexes | tip | 1 | 3.0 | 4.00 | 0 | PASS |
| Executor + reflexes | watchdog | 1 | 3.0 | 3.73 | 0 | PASS |
| Heel | “heel!” | 1 | 3.0 | 7.40 | 0 | PASS |
| Heel | Look for a person | 4 | 3.1 | 7.40 | 0 | PASS |
| Heel | Turn toward them | 3 | 3.0 | 6.07 | 0 | PASS |
| Heel | Hop closer, look again | 4 | 3.1 | 5.00 | 0 | PASS |
| Heel | Arrive: heart + wag | 3 | 3.0 | 3.00 | 0 | PASS |
| Reply | Replies go back over MQTT | 5 | 3.5 | 6.20 | 0 | PASS |
| Reply | yaw 358° after 2 spins | 5 | 3.5 | 4.07 | 0 | PASS |
| Reply | I am done | 3 | 3.0 | 3.80 | 0 | PASS |
| End card | Rover | 1 | 3.0 | 4.10 | 0 | PASS |
| End card | Offline LLM · guard · reflexes | 4 | 3.1 | 4.10 | 0 | PASS |
| End card | github.com/courtlanddoyle-gif/ME193-Robotics | 6 | 3.9 | 4.10 | 0 | PASS |


## transformer_explainer.mp4

- ffprobe duration: **190.80 s** (allowed 150–210 s) PASS; h264 1920x1080 yuv420p 30/1 fps, streams: video only
- rendered frames: caption regions change by exactly 0 while they must be still (table below). After H.264 decoding (5724 frames), comparing consecutive frames inside those regions: 0.0049% of pixels move by more than 4/255; the single worst pixel per frame is <= 3/255 in 99% of region checks (absolute worst 62/255; about 107 frames have a pixel jump above 20/255). Text is never re-drawn; these are H.264 compression differences only.
- max words on screen at once, per scene: Title + the problem 15, Tokenization 13, Embeddings 15, Self-attention 15, Stacking layers 9, Next-token prediction 14, Constrained output 15, Why it's slow 15, Recap 11

| Scene | Caption | Words | Required s | Actual still s | Changed frames | OK |
|---|---|---|---|---|---|---|
| Title + the problem | How a transformer LLM works | 5 | 3.5 | 6.00 | 0 | PASS |
| Title + the problem | Running example: Rover's on-board model, Qwen3.5-0.8B | 6 | 3.9 | 6.00 | 0 | PASS |
| Title + the problem | spin twice and then tell me your heading | 8 | 4.7 | 11.20 | 0 | PASS |
| Title + the problem | LLM | 1 | 3.0 | 11.20 | 0 | PASS |
| Title + the problem | spin ×2 | 2 | 3.0 | 7.33 | 0 | PASS |
| Title + the problem | JSON | 1 | 3.0 | 7.33 | 0 | PASS |
| Title + the problem | report yaw | 2 | 3.0 | 7.07 | 0 | PASS |
| Title + the problem | send | 1 | 3.0 | 6.80 | 0 | PASS |
| Tokenization | spin twice and then tell me your heading | 8 | 4.7 | 5.33 | 0 | PASS |
| Tokenization | spin | 1 | 3.0 | 11.87 | 0 | PASS |
| Tokenization | illustrative split | 2 | 3.0 | 11.87 | 0 | PASS |
| Tokenization | twice | 1 | 3.0 | 11.73 | 0 | PASS |
| Tokenization | and | 1 | 3.0 | 11.60 | 0 | PASS |
| Tokenization | then | 1 | 3.0 | 11.60 | 0 | PASS |
| Tokenization | tell | 1 | 3.0 | 11.47 | 0 | PASS |
| Tokenization | me | 1 | 3.0 | 11.33 | 0 | PASS |
| Tokenization | your | 1 | 3.0 | 11.20 | 0 | PASS |
| Tokenization | heading | 1 | 3.0 | 11.07 | 0 | PASS |
| Tokenization | one token | 2 | 3.0 | 9.07 | 0 | PASS |
| Tokenization | ␣ = space | 1 | 3.0 | 7.07 | 0 | PASS |
| Embeddings | each token → a vector (illustrative numbers) | 6 | 3.9 | 17.20 | 0 | PASS |
| Embeddings | spin | 1 | 3.0 | 17.20 | 0 | PASS |
| Embeddings | twice | 1 | 3.0 | 17.20 | 0 | PASS |
| Embeddings | and | 1 | 3.0 | 17.20 | 0 | PASS |
| Embeddings | then | 1 | 3.0 | 17.20 | 0 | PASS |
| Embeddings | tell | 1 | 3.0 | 17.20 | 0 | PASS |
| Embeddings | me | 1 | 3.0 | 17.20 | 0 | PASS |
| Embeddings | your | 1 | 3.0 | 17.20 | 0 | PASS |
| Embeddings | heading | 1 | 3.0 | 17.20 | 0 | PASS |
| Embeddings | + position | 1 | 3.0 | 9.60 | 0 | PASS |
| Self-attention | thicker = more attention (illustrative) | 4 | 3.1 | 27.20 | 0 | PASS |
| Self-attention | spin | 1 | 3.0 | 27.20 | 0 | PASS |
| Self-attention | twice | 1 | 3.0 | 27.20 | 0 | PASS |
| Self-attention | and | 1 | 3.0 | 27.20 | 0 | PASS |
| Self-attention | then | 1 | 3.0 | 27.20 | 0 | PASS |
| Self-attention | tell | 1 | 3.0 | 27.20 | 0 | PASS |
| Self-attention | me | 1 | 3.0 | 27.20 | 0 | PASS |
| Self-attention | your | 1 | 3.0 | 27.20 | 0 | PASS |
| Self-attention | heading | 1 | 3.0 | 27.20 | 0 | PASS |
| Self-attention | query | 1 | 3.0 | 23.60 | 0 | PASS |
| Self-attention | key | 1 | 3.0 | 23.33 | 0 | PASS |
| Self-attention | value | 1 | 3.0 | 23.07 | 0 | PASS |
| Stacking layers | token vectors | 2 | 3.0 | 19.20 | 0 | PASS |
| Stacking layers | attention | 1 | 3.0 | 19.20 | 0 | PASS |
| Stacking layers | feed-forward | 1 | 3.0 | 18.53 | 0 | PASS |
| Stacking layers | residual | 1 | 3.0 | 17.60 | 0 | PASS |
| Stacking layers | × many layers | 2 | 3.0 | 13.60 | 0 | PASS |
| Stacking layers | next-token scores | 2 | 3.0 | 13.60 | 0 | PASS |
| Next-token prediction | {"steps":[ | 1 | 3.0 | 25.20 | 0 | PASS |
| Next-token prediction | {"skill":" | 1 | 3.0 | 25.20 | 0 | PASS |
| Next-token prediction | next token? (illustrative) | 3 | 3.0 | 6.27 | 0 | PASS |
| Next-token prediction | spin | 1 | 3.0 | 6.27 | 0 | PASS |
| Next-token prediction | turn | 1 | 3.0 | 6.27 | 0 | PASS |
| Next-token prediction | wag | 1 | 3.0 | 6.27 | 0 | PASS |
| Next-token prediction | sit | 1 | 3.0 | 6.27 | 0 | PASS |
| Next-token prediction | spin | 1 | 3.0 | 20.80 | 0 | PASS |
| Next-token prediction | ","times": | 1 | 3.0 | 19.60 | 0 | PASS |
| Next-token prediction | next token? (illustrative) | 3 | 3.0 | 5.20 | 0 | PASS |
| Next-token prediction | 2 | 1 | 3.0 | 5.20 | 0 | PASS |
| Next-token prediction | 1 | 1 | 3.0 | 5.20 | 0 | PASS |
| Next-token prediction | 3 | 1 | 3.0 | 5.20 | 0 | PASS |
| Next-token prediction | 2 | 1 | 3.0 | 14.40 | 0 | PASS |
| Next-token prediction | }, | 0 | 3.0 | 13.07 | 0 | PASS |
| Next-token prediction | token by token | 3 | 3.0 | 13.07 | 0 | PASS |
| Next-token prediction | {"skill":" | 1 | 3.0 | 12.53 | 0 | PASS |
| Next-token prediction | report | 1 | 3.0 | 12.00 | 0 | PASS |
| Next-token prediction | ","what":[" | 1 | 3.0 | 11.60 | 0 | PASS |
| Next-token prediction | yaw | 1 | 3.0 | 11.07 | 0 | PASS |
| Next-token prediction | "]}, | 0 | 3.0 | 10.53 | 0 | PASS |
| Next-token prediction | {"skill":" | 1 | 3.0 | 10.00 | 0 | PASS |
| Next-token prediction | send | 1 | 3.0 | 9.60 | 0 | PASS |
| Next-token prediction | "}]} | 0 | 3.0 | 9.07 | 0 | PASS |
| Constrained output | {"skill":" | 1 | 3.0 | 10.93 | 0 | PASS |
| Constrained output | JSON-schema grammar | 2 | 3.0 | 10.93 | 0 | PASS |
| Constrained output | spin | 1 | 3.0 | 10.93 | 0 | PASS |
| Constrained output | fetch | 1 | 3.0 | 10.93 | 0 | PASS |
| Constrained output | turn | 1 | 3.0 | 10.93 | 0 | PASS |
| Constrained output | Paris | 1 | 3.0 | 10.93 | 0 | PASS |
| Constrained output | wag | 1 | 3.0 | 10.93 | 0 | PASS |
| Constrained output | jump | 1 | 3.0 | 10.93 | 0 | PASS |
| Constrained output | spin | 1 | 3.0 | 6.93 | 0 | PASS |
| Constrained output | turn | 1 | 3.0 | 6.93 | 0 | PASS |
| Constrained output | wag | 1 | 3.0 | 6.93 | 0 | PASS |
| Constrained output | allowed: 16 skills | 3 | 3.0 | 6.93 | 0 | PASS |
| Constrained output | 60 benchmark commands | 3 | 3.0 | 10.27 | 0 | PASS |
| Constrained output | LLM alone | 2 | 3.0 | 10.27 | 0 | PASS |
| Constrained output | + guard + fallback | 2 | 3.0 | 10.27 | 0 | PASS |
| Constrained output | 62% | 1 | 3.0 | 8.53 | 0 | PASS |
| Constrained output | 93% | 1 | 3.0 | 8.53 | 0 | PASS |
| Why it's slow | First call after boot | 4 | 3.1 | 14.00 | 0 | PASS |
| Why it's slow | prompt + examples ≈ 900 tokens | 4 | 3.1 | 14.00 | 0 | PASS |
| Why it's slow | read at ≈ 10 tokens/s | 4 | 3.1 | 13.33 | 0 | PASS |
| Why it's slow | warm-up: 105.7 s | 3 | 3.0 | 6.13 | 0 | PASS |
| Why it's slow | Each command: median 6.2 s | 5 | 3.5 | 15.20 | 0 | PASS |
| Why it's slow | cached: 923 tokens | 3 | 3.0 | 14.53 | 0 | PASS |
| Why it's slow | new: ≈ 19 | 2 | 3.0 | 12.53 | 0 | PASS |
| Why it's slow | written: ≈ 26 at 4.2/s | 4 | 3.1 | 12.27 | 0 | PASS |
| Recap | Recap | 1 | 3.0 | 13.60 | 0 | PASS |
| Recap | tokens | 1 | 3.0 | 13.20 | 0 | PASS |
| Recap | vectors | 1 | 3.0 | 12.80 | 0 | PASS |
| Recap | attention | 1 | 3.0 | 12.40 | 0 | PASS |
| Recap | × layers | 1 | 3.0 | 12.00 | 0 | PASS |
| Recap | next token | 2 | 3.0 | 11.73 | 0 | PASS |
| Recap | grammar | 1 | 3.0 | 11.33 | 0 | PASS |
| Recap | guard | 1 | 3.0 | 10.93 | 0 | PASS |
| Recap | Rover · ME-193 | 2 | 3.0 | 10.53 | 0 | PASS |
- 2x copy transformer_explainer_2x.mp4: 95.47 s. It is outside the reading-time rule and doesn't match the voice-over script.

Voice-over fit (140 wpm max):

- scene 1 Title + the problem: 39 words in 17.6 s = 133 wpm (max 41 words) PASS
- scene 2 Tokenization: 36 words in 17.6 s = 123 wpm (max 41 words) PASS
- scene 3 Embeddings: 38 words in 17.6 s = 130 wpm (max 41 words) PASS
- scene 4 Self-attention: 61 words in 27.6 s = 133 wpm (max 64 words) PASS
- scene 5 Stacking layers: 39 words in 19.6 s = 119 wpm (max 45 words) PASS
- scene 6 Next-token prediction: 52 words in 25.6 s = 122 wpm (max 59 words) PASS
- scene 7 Constrained output: 42 words in 21.6 s = 117 wpm (max 50 words) PASS
- scene 8 Why it's slow: 65 words in 29.6 s = 132 wpm (max 69 words) PASS
- scene 9 Recap: 29 words in 14.0 s = 124 wpm (max 32 words) PASS


Text contrast: 9 colour pairs, lowest 8.5:1 PASS
