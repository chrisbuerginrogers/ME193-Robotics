# Rover explainer videos

| File | What |
|---|---|
| `rover_system_1min.mp4` | 63 s, silent. How the whole system works, told by on-screen captions. |
| `transformer_explainer.mp4` | 3:11, silent. How a transformer LLM works, with Rover's model as the example. Made for a voice-over. |
| `transformer_explainer_2x.mp4` | 1:35, silent. Video 2 played at 2x speed. Captions are on screen for half as long, so it breaks the reading-time rule, and it doesn't match the voice-over script. |
| `transformer_voiceover_script.md` | What to say over video 2, one block per scene, with start/end times and the pace each block needs. |
| `RECORDING_GUIDE.md` | How to record the voice-over: setup, each scene's script with its on-screen cues, and how to add the audio. |
| `transformer_explainer_voiced.mp4` | Video 2 with your recorded voice-over (32 lines, each on its cue). Built by `python splice_lines.py takes/rover_voiceover_takes.zip`. |
| `takes/rover_voiceover_takes.zip` | Your 32 recorded takes, as downloaded from the recorder. |
| `recorder/recorder.html` | Line-by-line voice-over recorder: open it in Chrome/Edge/Firefox, record each of the 32 lines while the video plays muted at that moment, then download all takes as one zip. `recorder/lines.json` holds the lines, their cues and their moments. |
| `splice_lines.py` | Splices the recorder's takes (zip or folder) into video 2 at each line's moment, fitting every scene's lines inside that scene. Writes `transformer_explainer_voiced.mp4`. |
| `add_voiceover.py` | Puts your recording (one take, or one clip per scene) onto video 2 as `transformer_explainer_voiced.mp4`. |
| `contact_sheet_system.png`, `contact_sheet_transformer.png` | One thumbnail per scene, for review without watching. |
| `qa_report.md` | Output of the checks from the last render (reading times, stillness, durations, contrast, voice-over fit). |
| `make_videos.py` | The one script that makes all of the above. |

## Re-render

Needs Python 3, Pillow, numpy and ffmpeg (with libx264). It uses the Inter font if it's
installed, and DejaVu otherwise.

```bash
pip install pillow numpy
```

```bash
python make_videos.py
```

That renders both videos, the 2x copy of video 2, the contact sheets, the voice-over script and `qa_report.md`
into this folder, then runs every check. It takes about 3 minutes and exits non-zero if
any check fails. Re-running gives byte-identical MP4s: there is no unseeded randomness,
and ffmpeg runs single-threaded in bitexact mode.

Other options:

```bash
python make_videos.py --only system        # just video 1
```

```bash
python make_videos.py --check-only         # all checks, no encoding (about 30 s)
```

## Editing

- Each scene is one function in `make_videos.py` (`v1_*` for video 1, `v2_*` for
  video 2). Times inside a scene are seconds from the start of that scene.
- Durations are the second argument of `Scene(...)`. Scenes overlap by a 0.4 s crossfade.
- The voice-over text is the `VOICEOVER` list. The script regenerates
  `transformer_voiceover_script.md` with new timestamps and refuses any block faster than
  140 words per minute.
- If you change a caption, run `--check-only`. It fails if a caption is on screen for less
  than max(3 s, 0.4 s × words + 1.5 s), changes while it is visible, has more than 2 lines,
  is outside the 100 px margin, or pushes a scene past 15 words on screen.

## How it is drawn (the anti-jitter rules)

- Every sprite and text block is drawn once per scene into an RGBA image and pasted at
  integer pixel positions every frame. Text never moves, scales or rotates.
- Motion is stop-motion: a new pose every 4 frames, eased, along straight lines or arcs.
  At 30 fps that is 7.5 poses per second. (A strict "8 per second" would mean holding
  poses for 3.75 frames, so the 4-frame hold was kept.)
- The background is a seeded paper texture, drawn once. The only other randomness is the
  colours of the illustrative vectors, from a fixed seed per scene.
- Encoding: libx264, crf 18, yuv420p, 30 fps, no audio track. psy-rd, adaptive quantisation
  and B-frames are off, so the encoder doesn't keep re-sharpening still text.

## Where the numbers come from

Everything on screen is from this folder of the repo. What is only an illustration (the
token split, the vector values, the attention weights and the next-token bars) says
"illustrative" on screen.

- Qwen3.5-0.8B, MQTT broker and topics: `README.md`, `board/python/config.py`
- 93% / 62% on 60 benchmark commands: `README.md`
- ~900-token prompt read at ~10 tokens/s: `board/python/main.py`
- 923 cached tokens, ~19 new tokens per command, ~26 tokens per plan, 4.2 tokens/s,
  105.7 s warm-up, 6.2 s median: `tools/bench/results/v2/Qwen3.5-0.8B-Q4_0.summary.json`
- "yaw 358° after 2 spins": `docs/bringup_log.md` (first LLM runs on the robot)
- The guard refusing "what is the capital of France?" after the LLM proposed showing
  "Paris": `tools/bench/results/v2/Qwen3.5-0.8B-Q4_0.jsonl`
- 16 skills, reflexes, heel steps: `board/python/skills.py`, `guard.py`,
  `board/sketch/sketch.ino`
