#!/usr/bin/env python3
"""Probe a video file with ffprobe and flag common delivery problems.

Usage:
    python probe.py video.mp4
    python probe.py video.mp4 --expect-width 1920 --expect-height 1080 --expect-fps 30 --max-mb 50

Exit code 0 when all checks pass, 1 when any check fails, 2 on usage errors.
Only the standard library is used. ffprobe must be on PATH.

Checks stream metadata only. Audio is optional unless --require-audio is set.
Codec and pixel format warnings are advisory. This does not verify faststart,
constant frame cadence, decoded picture quality, loudness or intelligibility.
"""
from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
import sys
from fractions import Fraction
from pathlib import Path


def run_ffprobe(path: Path, timeout: float = 30) -> dict:
    cmd = ["ffprobe", "-v", "error", "-protocol_whitelist", "file", "-print_format", "json",
           "-show_format", "-show_streams", str(path.resolve())]
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                            stdin=subprocess.DEVNULL, timeout=timeout)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "ffprobe failed")
    return json.loads(result.stdout)


def parse_fps(value: str | None) -> float | None:
    if not value or value == "0/0":
        return None
    try:
        fps = float(Fraction(value))
        return fps if math.isfinite(fps) and fps > 0 else None
    except (ValueError, TypeError, ZeroDivisionError, OverflowError):
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("video", type=Path)
    parser.add_argument("--expect-width", type=int)
    parser.add_argument("--expect-height", type=int)
    parser.add_argument("--expect-fps", type=float)
    parser.add_argument("--max-mb", type=float, help="maximum file size in MiB")
    parser.add_argument("--max-seconds", type=float, help="maximum duration")
    parser.add_argument("--require-audio", action="store_true", help="fail if no audio stream is present")
    parser.add_argument("--timeout", type=float, default=30, help="ffprobe timeout in seconds (default 30)")
    args = parser.parse_args()
    for name in ("expect_width", "expect_height", "expect_fps", "max_mb", "max_seconds", "timeout"):
        value = getattr(args, name)
        if value is not None and (value <= 0 or (isinstance(value, float) and not math.isfinite(value))):
            parser.error(f"--{name.replace('_', '-')} must be finite and greater than 0")

    if not args.video.is_file():
        print(f"error: file not found: {args.video}", file=sys.stderr)
        return 2
    if shutil.which("ffprobe") is None:
        print("error: ffprobe not found on PATH (install FFmpeg)", file=sys.stderr)
        return 2

    try:
        info = run_ffprobe(args.video, args.timeout)
        size_mb = args.video.stat().st_size / 1_048_576
    except subprocess.TimeoutExpired:
        print(f"FAIL  ffprobe timed out after {args.timeout:g} seconds")
        return 1
    except (OSError, RuntimeError, OverflowError, json.JSONDecodeError) as exc:
        print(f"FAIL  cannot read file: {exc}")
        return 1

    streams = info.get("streams", [])
    fmt = info.get("format", {})
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)

    try:
        duration = float(fmt.get("duration", 0))
    except (TypeError, ValueError, OverflowError):
        duration = 0
    duration_known = math.isfinite(duration) and duration > 0

    problems: list[str] = []
    warnings: list[str] = []

    print(f"file      {args.video}")
    print(f"duration  {duration:.2f} s" if duration_known else "duration  unknown")
    print(f"size      {size_mb:.2f} MiB")

    if video is None:
        problems.append("no video stream")
    else:
        w, h = video.get("width"), video.get("height")
        fps = parse_fps(video.get("avg_frame_rate")) or parse_fps(video.get("r_frame_rate"))
        pix = video.get("pix_fmt")
        codec = video.get("codec_name")
        print(f"video     {codec} {w}x{h} @ {fps:.2f} fps, {pix}" if fps else f"video     {codec} {w}x{h}, {pix}")

        if not all(type(v) is int and v > 0 for v in (w, h)):
            problems.append("missing or invalid video dimensions")
        elif w % 2 or h % 2:
            problems.append(f"odd dimensions {w}x{h} (many players and encoders need even sizes)")
        if pix and pix != "yuv420p":
            warnings.append(f"pixel format {pix} is not yuv420p; some browsers and phones will not play it")
        if codec and codec not in ("h264", "hevc", "vp9", "av1"):
            warnings.append(f"video codec {codec} is uncommon for delivery")
        if args.expect_width and w != args.expect_width:
            problems.append(f"width {w} != expected {args.expect_width}")
        if args.expect_height and h != args.expect_height:
            problems.append(f"height {h} != expected {args.expect_height}")
        if args.expect_fps is not None:
            if fps is None:
                problems.append(f"unknown fps, expected {args.expect_fps}")
            elif not args.expect_fps - 0.05 <= fps <= args.expect_fps + 0.05:
                problems.append(f"fps {fps:.2f} != expected {args.expect_fps}")
        r_fps = parse_fps(video.get("r_frame_rate"))
        a_fps = parse_fps(video.get("avg_frame_rate"))
        if r_fps and a_fps and abs(r_fps - a_fps) > 0.5:
            warnings.append("variable frame rate suspected (r_frame_rate differs from avg_frame_rate)")

    if audio is None:
        (problems if args.require_audio else warnings).append("no audio stream")
    else:
        print(f"audio     {audio.get('codec_name')} {audio.get('sample_rate')} Hz, {audio.get('channels')} ch")
        if audio.get("codec_name") not in ("aac", "opus", "mp3", "vorbis"):
            warnings.append(f"audio codec {audio.get('codec_name')} is uncommon for delivery")

    if not duration_known:
        problems.append("duration is invalid or unknown")
    if args.max_mb and size_mb > args.max_mb:
        problems.append(f"size {size_mb:.1f} MiB exceeds limit {args.max_mb} MiB")
    if args.max_seconds and duration_known and duration > args.max_seconds:
        problems.append(f"duration {duration:.1f} s exceeds limit {args.max_seconds} s")

    print()
    for w_ in warnings:
        print(f"WARN  {w_}")
    for p_ in problems:
        print(f"FAIL  {p_}")
    if not problems and not warnings:
        print("OK    all checks passed")
    elif not problems:
        print("OK    passed with warnings")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
