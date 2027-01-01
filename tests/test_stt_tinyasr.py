"""TinyASR 오프라인 STT 엔진 단위 테스트 (네이티브 라이브러리 로드, 단어 그룹핑, 파이프라인 분기)."""

from __future__ import annotations

import ctypes
from pathlib import Path

from fcp_subtitler.core.models import SubtitleProfile, SubtitleSegment, WordToken
from fcp_subtitler.core.pipeline import run_pipeline
from fcp_subtitler.core.settings import SecretStore, SettingsStore
from fcp_subtitler.core.stt_tinyasr import (
    _parse_tinyasr_chunk_json,
    find_tinyasr_library,
    group_tinyasr_words_to_segments,
    merge_tinyasr_tokens,
    resolve_tinyasr_pack,
)


def test_tinyasr_native_library_loads_and_reports_version() -> None:
    lib_path = find_tinyasr_library()
    assert lib_path is not None and lib_path.is_file()
    lib = ctypes.CDLL(str(lib_path))
    lib.tinyasr_version.restype = ctypes.c_uint32
    assert lib.tinyasr_version() == 10


def test_resolve_tinyasr_pack_languages() -> None:
    assert resolve_tinyasr_pack("ko").filename == "ko.tzf"
    assert resolve_tinyasr_pack("auto").lang_code == "ko"
    assert resolve_tinyasr_pack("en").filename == "en-ru-uk.tzf"
    assert resolve_tinyasr_pack("ja").lang_code == "ja"
    assert resolve_tinyasr_pack("zh").lang_code == "zh-Hans"


def test_parse_tinyasr_chunk_json_and_group_segments() -> None:
    raw = (
        '[{"text": "이", "start": 0.44, "end": 0.48},'
        ' {"text": "래", "start": 0.76, "end": 0.92, "join": true},'
        ' {"text": "야", "start": 0.92, "end": 0.96, "join": true},'
        ' {"text": "됨.", "start": 1.24, "end": 1.28},'
        ' {"text": "진", "start": 2.52, "end": 2.56},'
        ' {"text": "짜", "start": 2.56, "end": 2.60, "join": true},'
        ' {"text": "말", "start": 2.84, "end": 2.88},'
        ' {"text": "도", "start": 3.16, "end": 3.32, "join": true}]'
    )
    raw_items = _parse_tinyasr_chunk_json(raw)
    words = merge_tinyasr_tokens(raw_items)
    assert [w.text for w in words] == ["이래야", "됨.", "진짜", "말도"]
    assert words[0] == WordToken(text="이래야", start_ms=440, end_ms=960)
    assert words[2] == WordToken(text="진짜", start_ms=2520, end_ms=2600)

    segments = group_tinyasr_words_to_segments(words, max_gap_ms=700)
    assert len(segments) == 2
    assert [s.text for s in segments] == ["이래야 됨.", "진짜 말도"]
    assert segments[0].start_ms == 440 and segments[0].end_ms == 1280
    assert segments[1].start_ms == 2520 and segments[1].end_ms == 3320


def test_run_pipeline_uses_tinyasr_without_groq_key(tmp_path: Path, monkeypatch) -> None:
    audio = tmp_path / "sample.mp3"
    audio.write_bytes(b"fake-audio")

    called: dict[str, object] = {}

    def _fake_transcribe(audio_path, **kwargs):
        called["audio_path"] = audio_path
        called["language"] = kwargs.get("language")
        called["threads"] = kwargs.get("threads")
        return [
            SubtitleSegment(
                id=1,
                start_ms=0,
                end_ms=1800,
                text="오프라인 테스트 자막입니다.",
                raw_text="오프라인 테스트 자막입니다.",
                words=[WordToken(text="오프라인", start_ms=0, end_ms=600)],
            )
        ], False

    monkeypatch.setattr("fcp_subtitler.core.pipeline.transcribe_with_tinyasr", _fake_transcribe)

    store = SettingsStore(base_dir=tmp_path / "app_support")
    secrets = SecretStore(service_name="com.fcpsubtitler.test.tinyasr", load_dotenv_file=False)
    profile = SubtitleProfile(
        stt_engine="tinyasr",
        language="ko",
        tinyasr_threads=3,
        save_fcpxml=True,
        save_txt=True,
    )

    res = run_pipeline(
        audio,
        profile=profile,
        output_dir=tmp_path / "out",
        raw_only=True,
        settings_store=store,
        secret_store=secrets,
    )

    assert called["audio_path"] == audio
    assert called["language"] == "ko"
    assert called["threads"] == 3
    assert res.srt_path and res.srt_path.is_file()
    assert res.fcpxml_path and res.fcpxml_path.is_file()
    assert "오프라인 테스트 자막입니다" in res.srt_path.read_text(encoding="utf-8")
