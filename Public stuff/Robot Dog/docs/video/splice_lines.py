#!/usr/bin/env python3
"""Splice line-by-line voice-over takes (from recorder/recorder.html) into the video.

    python splice_lines.py takes/                      # folder of s1_l1.webm, s1_l2.webm, ...
    python splice_lines.py rover_voiceover_takes.zip   # or the zip the recorder downloads

Each take loses its first 0.15 s and last 0.2 s (the recorder picks up the key press that
starts and stops it), then the silence at both ends. Then, scene by scene:
  1. "on cue": every line starts at its moment in recorder/lines.json ("at", seconds from
     scene start; lines without one follow the previous line after a short gap), never
     overlapping the previous line;
  2. if that runs past the scene's end, "packed": lines follow each other back to back;
  3. if even that is too long, that scene's lines are sped up just enough to fit (at most
     x1.12, pitch unchanged), and anything still too long is reported.
Missing lines are skipped, so you can splice a partial set to check how it sounds.

Writes transformer_explainer_voiced.mp4 (video copied untouched; AAC audio normalised toward -16 LUFS, peaks kept under -1.5 dB)
and prints a placement table. Needs ffmpeg/ffprobe on PATH.
"""

import argparse
import glob
import json
import os
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
GAP = 0.25          # seconds between consecutive lines when they follow each other
SR = 48000
HEAD_CUT = 0.15     # the recorder's Space/click at the start of every take
TAIL_CUT = 0.20     # ... and the one that stops it
MAX_TEMPO = 1.12    # most a scene's lines are sped up to fit it (pitch unchanged)


def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode:
        raise SystemExit(f"ffmpeg failed:\n{' '.join(cmd)}\n{p.stderr[-2000:]}")
    return p


def duration(path):
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
               "-of", "default=nw=1:nk=1", path]).stdout.strip()
    return float(out)


def trim(src, dst, head=HEAD_CUT, tail=TAIL_CUT):
    """Decode to 48 kHz mono WAV: drop the key-press clicks at both ends, then the silence."""
    total = duration(src)
    if total - head - tail < 0.5:            # very short take: don't cut into it
        head = tail = 0.0
    sil = "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.08"
    run(["ffmpeg", "-y", "-v", "error", "-i", src, "-ac", "1", "-ar", str(SR),
         "-af", f"atrim={head}:{total - tail:.3f},asetpts=N/SR/TB,{sil},areverse,{sil},areverse,"
                "afade=t=in:d=0.02,areverse,afade=t=in:d=0.04,areverse", dst])
    return duration(dst)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("takes", help="folder of takes, or the recorder's zip")
    ap.add_argument("--video", default=os.path.join(HERE, "transformer_explainer.mp4"))
    ap.add_argument("--out", default=os.path.join(HERE, "transformer_explainer_voiced.mp4"))
    args = ap.parse_args()

    data = json.load(open(os.path.join(HERE, "recorder", "lines.json"), encoding="utf-8"))
    tmp = tempfile.mkdtemp()
    folder = args.takes
    if zipfile.is_zipfile(folder):
        zipfile.ZipFile(folder).extractall(os.path.join(tmp, "zip"))
        folder = os.path.join(tmp, "zip")
    found = {}
    for f in glob.glob(os.path.join(folder, "**", "*"), recursive=True):
        stem = os.path.splitext(os.path.basename(f))[0]
        if os.path.isfile(f):
            found[stem] = f

    video_len = duration(args.video)
    placed, warnings, t_free = [], [], 0.0
    total_lines = 0
    print(f"{'line':7} {'take':>6} {'start':>7} {'end':>7}  scene window      how")
    for sc in data["scenes"]:
        s_start, s_end = sc["start"], min(sc["end"], video_len - 0.2)
        takes = []
        for ln in sc["lines"]:
            total_lines += 1
            src = found.get(ln["id"])
            if not src:
                warnings.append(f"{ln['id']}: no take found, skipped")
                continue
            wav = os.path.join(tmp, ln["id"] + ".wav")
            d = trim(src, wav)
            if d < 0.2:
                warnings.append(f"{ln['id']}: take is silent after trimming, skipped")
                continue
            takes.append([ln, wav, d])
        if not takes:
            continue
        t0 = max(s_start + 0.3, t_free)

        def layout(anchored, tempo):
            out, free = [], t0
            for ln, wav, d in takes:
                want = s_start + ln["at"] if (anchored and ln["at"] is not None) else free
                st = max(want, free)
                out.append((st, d / tempo))
                free = st + d / tempo + GAP
            return out, free - GAP

        how, tempo = "on cue", 1.0
        plan, last = layout(True, 1.0)
        if last > s_end:
            how = "packed"
            plan, last = layout(False, 1.0)
        if last > s_end:
            speech = sum(d for _, _, d in takes)
            room = s_end - t0 - GAP * (len(takes) - 1)
            tempo = min(MAX_TEMPO, speech / room) if room > 0 else MAX_TEMPO
            how = f"x{tempo:.2f} speed"
            plan, last = layout(False, tempo)
            if last > s_end + 0.05:
                warnings.append(f"scene {sc['n']}: still {last - s_end:.1f} s too long even at x{MAX_TEMPO}; "
                                f"re-record its lines a little faster or with shorter pauses")
        for (ln, wav, d), (st, dd) in zip(takes, plan):
            if tempo != 1.0:
                fast = wav[:-4] + "_fast.wav"
                run(["ffmpeg", "-y", "-v", "error", "-i", wav, "-af", f"atempo={tempo:.4f}", fast])
                wav = fast
            placed.append((ln["id"], wav, st, dd))
            print(f"{ln['id']:7} {dd:6.2f} {st:7.2f} {st + dd:7.2f}  {s_start:5.1f}–{sc['end']:5.1f}  {how}")
        t_free = last + GAP

    if not placed:
        raise SystemExit("no takes found (expected files named like s1_l1.webm)")

    # 1) mix every line onto one silent track as long as the video
    mix_wav = os.path.join(tmp, "mix.wav")
    cmd = ["ffmpeg", "-y", "-v", "error"]
    for _, wav, _, _ in placed:
        cmd += ["-i", wav]
    chains = [f"[{i}:a]adelay={round(s * 1000)}:all=1[a{i}]" for i, (_, _, s, _) in enumerate(placed)]
    mix = "".join(f"[a{i}]" for i in range(len(placed)))
    chains.append(f"{mix}amix=inputs={len(placed)}:normalize=0:dropout_transition=0,apad[m]")
    run(cmd + ["-filter_complex", ";".join(chains), "-map", "[m]", "-t", f"{video_len:.3f}", mix_wav])

    # 2) two-pass loudness normalisation to -16 LUFS (linear: one gain, no pumping)
    target = "I=-16:TP=-1.5:LRA=11"
    err = run(["ffmpeg", "-v", "info", "-i", mix_wav, "-af", f"loudnorm={target}:print_format=json",
               "-f", "null", "-"]).stderr
    m = json.loads(err[err.rindex("{"):err.rindex("}") + 1])
    norm = (f"loudnorm={target}:linear=true:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
            f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']},"
            f"aresample={SR}")

    # 3) put it under the untouched picture
    run(["ffmpeg", "-y", "-v", "error", "-i", args.video, "-i", mix_wav, "-map", "0:v", "-map", "1:a",
         "-af", norm, "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-t", f"{video_len:.3f}",
         "-movflags", "+faststart", args.out])

    print(f"\n{len(placed)} of {total_lines} lines placed -> {args.out}")
    for w in warnings:
        print("  note:", w)


if __name__ == "__main__":
    main()
