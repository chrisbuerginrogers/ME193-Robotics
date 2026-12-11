# Recording the voice-over for transformer_explainer.mp4

This guide has each scene's script next to its on-screen cues, so you can read from one page.
The plain script with the timing table is in `transformer_voiceover_script.md`.

## Setup

- **A quiet, soft room.** Close the door, turn off fans, and record near curtains or a bed, not bare walls.
- **Mic.** A phone voice-memo app or a headset mic is fine. Keep it 15–20 cm from your mouth, slightly to the side so you don't pop your P's.
- **Level check.** Record 10 seconds and play it back. It shouldn't crackle when you speak loudly.
- **Format.** Save as WAV or M4A. Any common audio format works with `add_voiceover.py`.
- **Watch while you read.** Play `transformer_explainer.mp4` muted on one screen and read from this page on another (or from a printout).

## Easiest: the line-by-line recorder

1. Download this branch (GitHub → Code → Download ZIP) and unzip it, so `recorder/recorder.html` sits next to `transformer_explainer.mp4`.
2. Double-click `docs/video/recorder/recorder.html`. It opens in your browser. Use Chrome, Edge or Firefox on a laptop, and allow the microphone when asked.
3. For each line press **Space**, read it, press **Space** again. The video plays muted from that line's moment while you talk, and the page moves on to the next line. Click any line on the left to redo it, and press **P** to hear a take. Takes are kept in the browser, so you can stop and come back later.
4. Click **Download all takes (.zip)**. Upload `rover_voiceover_takes.zip` to `docs/video/takes/` on the `videos` branch: GitHub → Add file → Upload files, then pick the `videos` branch.
5. Splice: `python splice_lines.py takes/rover_voiceover_takes.zip`. Each take is trimmed of silence and placed at its line's moment. If a scene's lines don't fit, they're packed closer, then sped up by at most 1.12×, and the script tells you which scene to re-record.

## Two other ways to record

**A. One clip per scene (recommended).** Record each scene separately and name the files `scene1.wav` … `scene9.wav` (or `.m4a`) in one folder. Re-do any scene you fumble without redoing the rest. The script starts each clip exactly when its scene starts, so you only have to fit each clip inside its window. Start talking right after you press record, or trim the silence at the front.

**B. One take for the whole video.** Start the video and the recording at the same time and read along, using the cues below. If you start the recording a little early, `--offset -1.5` (for example) trims that lead-in.

## Put it on the video

Needs ffmpeg (Windows: `winget install ffmpeg`; Mac: `brew install ffmpeg`). Run these from this folder.

One clip per scene (the folder is called `takes` here):

```bash
python add_voiceover.py takes
```

One take:

```bash
python add_voiceover.py my_take.m4a
```

It writes `transformer_explainer_voiced.mp4`. The picture is copied untouched, and your voice is evened out to a standard loudness. In per-scene mode it prints each clip's length next to the room it has and flags any clip that would run into the next scene.

## Pacing

Every block fits at 140 words per minute or slower. Most need about 120–133, a calm explaining pace. Scenes 1, 4 and 8 are the tightest (about 133 wpm). If a clip comes out too long, speed up a little rather than cutting words, or tell me and I'll trim that block.

Numbers: say "Qwen three-point-five", "zero-point-eight billion", "four-point-two", "six-point-two".

## Scene by scene

### Scene 1: Title + the problem (0:00.0 – 0:17.6, 17.6 s, 39 words)

> Rover's brain is a small language model, Qwen 3.5 with 0.8 billion parameters, running on the board itself. Its job is translation: take a sentence like "spin twice and then tell me your heading" and write a JSON plan.

On screen:

- **0:00.0** Title: "How a transformer LLM works"
- **0:06.4** Title clears; the command card and the purple LLM box appear
- **0:07.4** Paper slips flow into the box, then out
- **0:10.2** Green plan cards: spin ×2 / report yaw / send

Timing: Start right away. "spin twice…" should land while the command card is up.

### Scene 2: Tokenization (0:17.6 – 0:35.2, 17.6 s, 36 words)

> First, tokenization. The model doesn't read letters; the text is cut into tokens: whole words, word pieces and punctuation. The space usually travels with the next word. This split is illustrative; the real tokenizer may differ.

On screen:

- **0:18.0** The sentence card
- **0:19.1** Scissors snip between the words
- **0:23.2** The sentence becomes token tiles + "illustrative split"
- **0:26.1** "one token" brace under "twice"
- **0:28.1** "␣ = space"

Timing: The tiles appear about when you say "cut into tokens".

### Scene 3: Embeddings (0:35.2 – 0:52.8, 17.6 s, 38 words)

> Each token is looked up in a table and becomes a vector, a long list of numbers, shown here as colored cells. Tokens with similar meanings get similar vectors. Position information is added, so word order isn't lost.

On screen:

- **0:35.6** Tiles + "each token → a vector"
- **0:36.2** Coloured cells fill each column (about 4 s)
- **0:43.2** Purple "position" row

Timing: Relaxed scene; "position" lands a few seconds after the purple row appears. That's fine.

### Scene 4: Self-attention (0:52.8 – 1:20.4, 27.6 s, 61 words)

> Then self-attention, where tokens share information. "Twice" looks back at "spin", so it knows what to repeat; thicker arrows mean more attention. Now "heading" attends most to "tell": that's what to report. Each token makes a query, a key and a value. Its query is compared with earlier tokens' keys; good matches get more weight. Then it blends in their values.

On screen:

- **0:53.2** Token tiles + "thicker = more attention"
- **0:54.3** Orange ring on "twice"
- **0:54.8** Thick arrow twice → spin
- **0:56.8** query / key / value boxes
- **1:03.8** Ring moves to "heading"
- **1:04.3** Arrows from heading; thickest to "tell"

Timing: Say "Twice looks back at spin" while the twice arrow is showing, and "Now heading" around 1:04, when the ring moves.

### Scene 5: Stacking layers (1:20.4 – 1:40.0, 19.6 s, 39 words)

> Attention plus a small feed-forward network makes one block. Residual connections add each block's input back onto its output, so nothing gets lost. The model stacks many of these blocks, and each one refines the vectors a little more.

On screen:

- **1:20.8** "attention" box
- **1:21.4** "feed-forward" box and the ⊕ signs
- **1:22.4** Orange residual lines
- **1:23.4** The stack builds, one block at a time
- **1:26.4** "× many layers", "next-token scores"
- **1:28.4** A vector climbs the stack (about 4.5 s)

Timing: The words trail the stack a little; that's fine, it stays on screen.

### Scene 6: Next-token prediction (1:40.0 – 2:05.6, 25.6 s, 52 words)

> The model scores every possible next token. After "skill", "spin" wins, so it's appended. Then the new token goes through the stack to choose the next one: "two". It keeps going, one token at a time, until the plan is finished. On Rover, each token takes about a quarter of a second.

On screen:

- **1:40.4** `{"steps":[{"skill":"`
- **1:41.0** Bar chart: spin / turn / wag / sit
- **1:43.6** "spin" circled
- **1:44.8** "spin" added to the JSON
- **1:47.2** Second chart: 2 / 1 / 3
- **1:50.0** "2" circled
- **1:51.1** "2" added
- **1:52.5** "token by token"; the rest of the JSON fills in (about 4 s)

Timing: "spin wins" lands just after it's circled; "two" just after the 2 is added.

### Scene 7: Constrained output (2:05.6 – 2:27.2, 21.6 s, 42 words)

> A tiny model can write nonsense, so Rover's JSON schema becomes a grammar that blocks any token breaking it: only the sixteen skills, or a refusal, can come out. On sixty test commands: 62 percent alone, 93 with the guard and fallback.

On screen:

- **2:06.0** Candidate tokens + the grammar gate
- **2:08.6** Dots run to the gate
- **2:09.6** ✓ / ✗ marks, "allowed: 16 skills"
- **2:16.8** Switch to "60 benchmark commands" bars
- **2:18.6** 62% and 93% appear

Timing: Say the 62 / 93 numbers once the bars appear (about 2:17 on).

### Scene 8: Why it's slow (2:27.2 – 2:56.8, 29.6 s, 65 words)

> Why so slow? Rover's instructions and examples are about 900 tokens. Reading a prompt runs in batches, about ten tokens a second here, so the first call took almost two minutes. After that, the prompt cache keeps them: each command adds only about 19 new tokens. Writing the answer is one token at a time, 4.2 per second, so the median plan takes 6.2 seconds.

On screen:

- **2:27.6** "First call after boot", prompt ≈ 900 tokens
- **2:28.2** Magnifier reads the prompt (7 s), "read at ≈ 10 tokens/s"
- **2:35.4** "warm-up: 105.7 s"
- **2:41.6** Switch to "Each command: median 6.2 s"
- **2:42.2** "cached: 923 tokens"
- **2:43.2** Magnifier reads the new tokens, "new: ≈ 19"
- **2:44.4** Green tokens written one by one, "written: ≈ 26 at 4.2/s"

Timing: "almost two minutes" should land about when the screen switches to "Each command" (about 2:41).

### Scene 9: Recap (2:56.8 – 3:10.8, 14.0 s, 29 words)

> Recap: tokens become vectors, attention and stacked layers mix them, the model predicts one token at a time, the grammar keeps it valid, and the guard keeps it honest.

On screen:

- **2:57.2** "Recap"
- **2:57.6** The chain of chips builds left to right (about 2.5 s)

Timing: Finish before 3:10.8, the end of the video.
