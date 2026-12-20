"""Run the bundled media checks as local CLIs on disposable Armenian fixtures."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import wave

import pytest

from tests.zavod.media_helpers import tiny_mp4, tiny_wav


SKILLS = Path(__file__).resolve().parents[2] / ".agents" / "skills"
CAPTIONS = SKILLS / "captions-media-accessibility/scripts/validate_captions.py"
LOUDNESS = SKILLS / "audio-mixing-mastering/scripts/measure_loudness.py"
PROBE = SKILLS / "video-qa/scripts/probe.py"
needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="requires FFmpeg")


def cli(script, path, *options, code=0):
    result = subprocess.run(
        [sys.executable, "-B", script, path.name, *options], cwd=path.parent,
        capture_output=True, text=True, encoding="utf-8", timeout=15,
    )
    assert result.returncode == code, (result.stdout, result.stderr)
    assert "Traceback" not in result.stderr
    return result.stdout


def test_armenian_caption_readability_boundary(tmp_path):
    path = tmp_path / "հայերեն գրվածք.srt"
    path.write_text("1\n00:00:00,000 --> 00:00:01,000\nԲարև։\n", encoding="utf-8-sig")
    strict = ("--max-chars-per-line", "5", "--warnings-as-errors")
    report = json.loads(cli(CAPTIONS, path, *strict, "--cps-warning", "5"))
    assert report["summary"] == {"files": 1, "cues": 1, "errors": 0, "warnings": 0}
    fast = json.loads(cli(CAPTIONS, path, *strict, "--cps-warning", "4.9", code=2))
    assert fast["findings"][0]["code"] == "characters_per_second"
    cli(CAPTIONS, path, "--cps-warning", "nan", code=2)


def test_studio_default_uses_visible_characters(tmp_path):
    path = tmp_path / "subs.srt"
    timing = "1\n00:00:00,000 --> 00:00:01,000\n"
    exact = r"{\an8}<i>" + "Ա" * 16 + "&amp;</i>"
    path.write_text(timing + exact, encoding="utf-8")
    cli(CAPTIONS, path, "--warnings-as-errors")
    path.write_text(timing + exact + "։", encoding="utf-8")
    report = json.loads(cli(CAPTIONS, path, "--warnings-as-errors", code=2))
    assert report["findings"][0]["code"] == "characters_per_second"


@pytest.mark.parametrize("text,code,finding", [
    ("WEBVTT\n\n", 2, "no_cues"),
    ("WEBVTT\n\n00:00.000 --> 00:01.000\nՄեկ\n\nNOTE editor\n00:01.000 --> 00:02.000\nԵրկու",
     3, "webvtt_note_invalid"),
    ("WEBVTT\n\n00:00.000 --> 00:01.000\nՄեկ\n00:01.000 --> 00:02.000\nԵրկու", 2, "cue_separator_missing"),
    ("WEBVTT\n\n00:00.000 --> 00:02.000\nՄեկ\n\n00:01.000 --> 00:03.000\nԵրկու", 2, "cue_overlap"),
    ("WEBVTT\n\n00:00.000 --> 00:61.000\nՄեկ", 3, "timestamp_syntax"),
])
def test_malformed_caption_has_diagnostic(tmp_path, text, code, finding):
    path = tmp_path / "մեկ.vtt"
    path.write_text(text, encoding="utf-8")
    report = json.loads(cli(CAPTIONS, path, code=code))
    assert finding in {item["code"] for item in report["findings"] if item["severity"] == "error"}


@needs_ffmpeg
def test_loudness_tone_and_peak_ceiling(tmp_path):
    tone = tiny_wav(tmp_path / "չափել ձայնը.wav", seconds=1)
    original = tone.read_bytes()
    report = json.loads(cli(LOUDNESS, tone, "--target-lufs", "-22", "--lufs-tolerance", "1"))
    assert report["status"] == "pass"
    assert report["measurements"]["true_peak_dbtp"] == pytest.approx(-18.06, abs=0.2)
    failed = json.loads(cli(LOUDNESS, tone, "--target-true-peak", "-19", code=2))
    assert failed["targets"]["status"] == "fail"
    assert tone.read_bytes() == original


@needs_ffmpeg
def test_missing_stream_and_digital_silence_cannot_pass_loudness(tmp_path):
    no_audio = tiny_mp4(tmp_path / "video only.mp4")
    silence = tmp_path / "silence.wav"
    with wave.open(str(silence), "wb") as output:
        output.setparams((1, 2, 48000, 0, "NONE", ""))
        output.writeframes(bytes(96000))
    for source in (no_audio, silence):
        assert json.loads(cli(LOUDNESS, source, code=3))["status"] == "error"


@needs_ffmpeg
@pytest.mark.skipif(not shutil.which("ffprobe"), reason="requires ffprobe")
def test_video_expectations_and_optional_audio(tmp_path):
    clip = tiny_mp4(tmp_path / "առանց ձայնի.mp4", seconds=1)
    options = ("--expect-width", "64", "--expect-height", "64", "--expect-fps", "10", "--max-seconds", "1")
    facts = cli(PROBE, clip, *options)
    assert "64x64 @ 10.00 fps" in facts and "WARN  no audio stream" in facts
    assert "FAIL  no audio stream" in cli(PROBE, clip, "--require-audio", code=1)
    assert "expected 1080" in cli(PROBE, clip, "--expect-width", "1080", code=1)
    assert "expected 30" in cli(PROBE, clip, "--expect-fps", "30", code=1)
    assert "exceeds limit" in cli(PROBE, clip, "--max-seconds", "0.99", code=1)
    cli(PROBE, clip, "--max-mb", "inf", code=2)

    tone = tiny_wav(tmp_path / "tone.wav", seconds=1)
    muxed = tmp_path / "with audio.mkv"
    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", clip, "-i", tone, "-c", "copy", muxed],
        cwd=tmp_path, check=True, timeout=15,
    )
    assert "pcm_s16le" in cli(PROBE, muxed, "--require-audio")
