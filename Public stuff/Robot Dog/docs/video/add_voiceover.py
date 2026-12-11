#!/usr/bin/env python3
"""Put your recorded voice-over onto transformer_explainer.mp4.

Two ways to record (see RECORDING_GUIDE.md):

  One take for the whole video:
      python add_voiceover.py my_take.wav
      python add_voiceover.py my_take.m4a --offset 0.5   # start the voice 0.5 s later
                                                          # (negative trims a lead-in)

  One clip per scene (scene1.wav ... scene9.wav, any audio format, in one folder):
      python add_voiceover.py takes/
  Each clip starts exactly when its scene starts. A clip longer than its scene is
  reported, because it would run into the next one.

Writes transformer_explainer_voiced.mp4 next to this file (or --out PATH). The
picture is copied untouched; only an audio track is added. The voice is
loudness-normalised (-16 LUFS) so it plays at a sensible volume everywhere.

Needs ffmpeg/ffprobe on PATH.
"""

import argparse
import glob
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=nw=1:nk=1", path], capture_output=True, text=True)
    try:
        return float(out.stdout.strip())
    except ValueError:
        raise SystemExit(f"can't read {path}: {out.stderr.strip()}")


def scene_windows():
    """(start, end) of each scene in seconds, from the renderer itself."""
    import make_videos as mv
    scenes = mv.video_transformer()
    starts, total = mv.timeline(scenes)
    starts = [s / mv.FPS for s in starts]
    ends = starts[1:] + [total / mv.FPS]
    return [(s, e, sc.name) for s, e, sc in zip(starts, ends, scenes)]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("audio", help="one audio file, or a folder with scene1..scene9 clips")
    ap.add_argument("--video", default=os.path.join(HERE, "transformer_explainer.mp4"))
    ap.add_argument("--out", default=os.path.join(HERE, "transformer_explainer_voiced.mp4"))
    ap.add_argument("--offset", type=float, default=0.0,
                    help="one-take mode: seconds to shift the voice (+ later, - earlier)")
    args = ap.parse_args()

    vdur = duration(args.video)
    inputs, filters = ["-i", args.video], []

    if os.path.isdir(args.audio):
        clips = {}
        for p in glob.glob(os.path.join(args.audio, "*")):
            m = re.match(r"scene0?(\d+)\.", os.path.basename(p).lower())
            if m:
                clips[int(m.group(1))] = p
        wins = scene_windows()
        if not clips:
            raise SystemExit("no scene1..scene9 files found in " + args.audio)
        labels = []
        print(f"{'scene':<28}{'starts':>8}{'clip':>8}{'room':>8}")
        for n in sorted(clips):
            if not 1 <= n <= len(wins):
                raise SystemExit(f"scene{n}: the video has scenes 1-{len(wins)}")
            s, e, name = wins[n - 1]
            d = duration(clips[n])
            flag = ""
            if d > e - s + 0.05:
                flag = ("  <-- runs into the next scene" if n < len(wins)
                        else "  <-- runs past the end and will be cut")
            print(f"{n} {name:<26}{s:>7.1f}s{d:>7.1f}s{e - s:>7.1f}s{flag}")
            k = len(labels) + 1
            inputs += ["-i", clips[n]]
            filters.append(f"[{k}:a]aresample=48000,adelay={int(round(s * 1000))}:all=1[a{k}]")
            labels.append(f"[a{k}]")
        missing = [n for n in range(1, len(wins) + 1) if n not in clips]
        if missing:
            print("no clip for scene(s)", ", ".join(map(str, missing)), "(left silent)")
        filters.append("".join(labels) + f"amix=inputs={len(labels)}:normalize=0:dropout_transition=0[mix]")
    else:
        adur = duration(args.audio)
        end = adur + args.offset
        print(f"voice {adur:.1f} s, video {vdur:.1f} s")
        if end > vdur + 0.05:
            print(f"warning: the voice runs {end - vdur:.1f} s past the end of the video and will be cut")
        inputs += ["-i", args.audio]
        if args.offset >= 0:
            filters.append(f"[1:a]aresample=48000,adelay={int(round(args.offset * 1000))}:all=1[mix]")
        else:
            filters.append(f"[1:a]aresample=48000,atrim=start={-args.offset},asetpts=PTS-STARTPTS[mix]")

    filters.append("[mix]loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000,apad[out]")
    cmd = ["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", ";".join(filters),
           "-map", "0:v", "-map", "[out]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
           "-t", f"{vdur:.3f}", "-movflags", "+faststart", args.out]
    subprocess.run(cmd, check=True)
    print(f"wrote {args.out} ({duration(args.out):.1f} s)")


if __name__ == "__main__":
    main()
