"""오디오 전처리, FPS 매칭 및 ffprobe 감지 단위 테스트."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from fcp_subtitler.core.audio import (
    detect_fps,
    match_nearest_fps,
    prepare_audio_for_groq,
)


@pytest.mark.parametrize(
    ("raw_fps", "expected"),
    [
        (23.976, "23.98"),
        (24.0, "24"),
        (25.0, "25"),
        (29.97, "29.97"),
        (30.0, "30"),
        (50.0, "50"),
        (59.94, "59.94"),
        (60.0, "60"),
        (0.0, "30"),
    ],
)
def test_match_nearest_fps(raw_fps: float, expected: str) -> None:
    assert match_nearest_fps(raw_fps) == expected


def test_prepare_audio_under_limit_returns_original(tmp_path: Path) -> None:
    mp3 = tmp_path / "sample.mp3"
    mp3.write_bytes(b"ID3" + b"\x00" * 1024)
    result = prepare_audio_for_groq(mp3, work_dir=tmp_path / "work", max_bytes=10_000)
    assert result == mp3


def test_prepare_audio_over_limit_invokes_ffmpeg(tmp_path: Path) -> None:
    mp3 = tmp_path / "big.mp3"
    mp3.write_bytes(b"\x00" * 2048)
    work_dir = tmp_path / "work"
    fake_ffmpeg = tmp_path / "ffmpeg"
    fake_ffmpeg.write_text("#!/bin/sh\n", encoding="utf-8")

    def fake_run(cmd, **_kwargs):
        out_file = Path(cmd[-1])
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_bytes(b"compressed")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    with patch("fcp_subtitler.core.audio.subprocess.run", side_effect=fake_run) as mock_run:
        result = prepare_audio_for_groq(
            mp3,
            work_dir=work_dir,
            max_bytes=1000,
            ffmpeg_path=fake_ffmpeg,
        )

    assert result == work_dir / "big_groq_16k.mp3"
    cmd_args = mock_run.call_args.args[0]
    assert "-ac" in cmd_args and "1" in cmd_args
    assert "-ar" in cmd_args and "16000" in cmd_args
    assert "-b:a" in cmd_args and "64k" in cmd_args


def test_detect_fps_parses_ffprobe_output(tmp_path: Path) -> None:
    mp4 = tmp_path / "clip.mp4"
    mp4.write_bytes(b"fake")
    fake_probe = tmp_path / "ffprobe"
    fake_probe.write_text("", encoding="utf-8")

    payload = json.dumps({"streams": [{"avg_frame_rate": "30000/1001", "r_frame_rate": "30000/1001"}]})
    with patch(
        "fcp_subtitler.core.audio.subprocess.run",
        return_value=subprocess.CompletedProcess([], 0, stdout=payload, stderr=""),
    ):
        assert detect_fps(mp4, ffprobe_path=fake_probe) == "29.97"
