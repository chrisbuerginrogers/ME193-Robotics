# Voice-over script: transformer_explainer.mp4

Read one block per scene. Each block fits its scene at a relaxed 140 words per minute or slower (the "pace" column is what you need to hit; lower is more relaxed). Scenes crossfade for 0.4 s; the window below runs from the start of a scene to the start of the next one, so blocks never overlap.

Reading numbers: "Qwen 3.5" as "Qwen three-point-five", "0.8 billion" as "zero-point-eight billion", "4.2" as "four-point-two", "6.2" as "six-point-two".

| # | Scene | Start | End | Window | Words | Max words at 140 wpm | Pace needed |
|---|---|---|---|---|---|---|---|
| 1 | Title + the problem | 0:00.0 | 0:17.6 | 17.6 s | 39 | 41 | 133 wpm |
| 2 | Tokenization | 0:17.6 | 0:35.2 | 17.6 s | 36 | 41 | 123 wpm |
| 3 | Embeddings | 0:35.2 | 0:52.8 | 17.6 s | 38 | 41 | 130 wpm |
| 4 | Self-attention | 0:52.8 | 1:20.4 | 27.6 s | 61 | 64 | 133 wpm |
| 5 | Stacking layers | 1:20.4 | 1:40.0 | 19.6 s | 39 | 45 | 119 wpm |
| 6 | Next-token prediction | 1:40.0 | 2:05.6 | 25.6 s | 52 | 59 | 122 wpm |
| 7 | Constrained output | 2:05.6 | 2:27.2 | 21.6 s | 42 | 50 | 117 wpm |
| 8 | Why it's slow | 2:27.2 | 2:56.8 | 29.6 s | 65 | 69 | 132 wpm |
| 9 | Recap | 2:56.8 | 3:10.8 | 14.0 s | 29 | 32 | 124 wpm |

## Scene 1: Title + the problem  (0:00.0 – 0:17.6, 17.6 s, 39 words)

Rover's brain is a small language model, Qwen 3.5 with 0.8 billion parameters, running on the board itself. Its job is translation: take a sentence like "spin twice and then tell me your heading" and write a JSON plan.

## Scene 2: Tokenization  (0:17.6 – 0:35.2, 17.6 s, 36 words)

First, tokenization. The model doesn't read letters; the text is cut into tokens: whole words, word pieces and punctuation. The space usually travels with the next word. This split is illustrative; the real tokenizer may differ.

## Scene 3: Embeddings  (0:35.2 – 0:52.8, 17.6 s, 38 words)

Each token is looked up in a table and becomes a vector, a long list of numbers, shown here as colored cells. Tokens with similar meanings get similar vectors. Position information is added, so word order isn't lost.

## Scene 4: Self-attention  (0:52.8 – 1:20.4, 27.6 s, 61 words)

Then self-attention, where tokens share information. "Twice" looks back at "spin", so it knows what to repeat; thicker arrows mean more attention. Now "heading" attends most to "tell": that's what to report. Each token makes a query, a key and a value. Its query is compared with earlier tokens' keys; good matches get more weight. Then it blends in their values.

## Scene 5: Stacking layers  (1:20.4 – 1:40.0, 19.6 s, 39 words)

Attention plus a small feed-forward network makes one block. Residual connections add each block's input back onto its output, so nothing gets lost. The model stacks many of these blocks, and each one refines the vectors a little more.

## Scene 6: Next-token prediction  (1:40.0 – 2:05.6, 25.6 s, 52 words)

The model scores every possible next token. After "skill", "spin" wins, so it's appended. Then the new token goes through the stack to choose the next one: "two". It keeps going, one token at a time, until the plan is finished. On Rover, each token takes about a quarter of a second.

## Scene 7: Constrained output  (2:05.6 – 2:27.2, 21.6 s, 42 words)

A tiny model can write nonsense, so Rover's JSON schema becomes a grammar that blocks any token breaking it: only the sixteen skills, or a refusal, can come out. On sixty test commands: 62 percent alone, 93 with the guard and fallback.

## Scene 8: Why it's slow  (2:27.2 – 2:56.8, 29.6 s, 65 words)

Why so slow? Rover's instructions and examples are about 900 tokens. Reading a prompt runs in batches, about ten tokens a second here, so the first call took almost two minutes. After that, the prompt cache keeps them: each command adds only about 19 new tokens. Writing the answer is one token at a time, 4.2 per second, so the median plan takes 6.2 seconds.

## Scene 9: Recap  (2:56.8 – 3:10.8, 14.0 s, 29 words)

Recap: tokens become vectors, attention and stacked layers mix them, the model predicts one token at a time, the grammar keeps it valid, and the guard keeps it honest.

---
Numbers in this script come from the repo: Qwen3.5-0.8B (README, config.py), 16 skills (board/python/skills.py), 62% / 93% on 60 commands (README), ~900-token prompt read at ~10 tokens/s (main.py), 923 cached tokens, ~19 new tokens, 4.2 tokens/s, ~26 tokens per plan, 105.7 s warm-up and 6.2 s median (tools/bench/results/v2/Qwen3.5-0.8B-Q4_0.summary.json). "A quarter of a second per token" is 1 / 4.2 tokens/s.
