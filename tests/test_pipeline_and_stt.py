"""Groq STT 캐시 및 전체 파이프라인 오케스트레이션 단위 테스트."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from fcp_subtitler.core.models import (
    ProofreadBatchResponse,
    ProofreadItem,
    SubtitleProfile,
)
from fcp_subtitler.core.pipeline import run_pipeline
from fcp_subtitler.core.settings import SecretStore, SettingsStore
from fcp_subtitler.core.stt_groq import transcribe_with_groq


class _FakeGroqClient:
    def __init__(self) -> None:
        self.calls = 0
        self.audio = SimpleNamespace(transcriptions=SimpleNamespace(create=self._create))

    def _create(self, **_kwargs):
        self.calls += 1
        return {
            "text": "안녕하세요 오늘 자막 테스트입니다.",
            "segments": [
                {"start": 0.0, "end": 2.0, "text": "안녕하세요 오늘 자막 테스트입니다."},
                {"start": 2.2, "end": 4.0, "text": "파이널 컷 프로로 바로 열어요."},
            ],
            "words": [
                {"word": "안녕하세요", "start": 0.0, "end": 0.5},
                {"word": "오늘", "start": 0.6, "end": 0.9},
            ],
        }


class _FakeGeminiClient:
    def __init__(self) -> None:
        self.models = SimpleNamespace(generate_content=self._generate)

    def _generate(self, **_kwargs):
        return SimpleNamespace(
            parsed=ProofreadBatchResponse(
                items=[
                    ProofreadItem(id=1, text="안녕하세요 오늘 자막 테스트입니다."),
                    ProofreadItem(id=2, text="Final Cut Pro로 바로 열어요."),
                ]
            ),
            text=None,
        )


def test_transcribe_with_groq_uses_sha256_cache(tmp_path: Path) -> None:
    audio = tmp_path / "sample.mp3"
    audio.write_bytes(b"ID3test-audio-bytes")
    cache_dir = tmp_path / "cache"
    client = _FakeGroqClient()

    segs1, from_cache1 = transcribe_with_groq(
        audio,
        api_key="test",
        cache_dir=cache_dir,
        use_cache=True,
        client=client,
    )
    assert from_cache1 is False
    assert client.calls == 1
    assert len(segs1) == 2
    assert len(segs1[0].words) == 2

    segs2, from_cache2 = transcribe_with_groq(
        audio,
        api_key="test",
        cache_dir=cache_dir,
        use_cache=True,
        client=client,
    )
    assert from_cache2 is True
    assert client.calls == 1  # 캐시 적중으로 재호출 없음
    assert segs2 == segs1


def test_run_pipeline_end_to_end_outputs_all_files(tmp_path: Path) -> None:
    audio = tmp_path / "vlog.mp3"
    audio.write_bytes(b"ID3vlog-bytes")
    store = SettingsStore(base_dir=tmp_path / "app_support")
    secrets = SecretStore(load_dotenv_file=False)
    profile = SubtitleProfile(
        fps="30",
        save_raw_srt=True,
        save_txt=True,
        save_fcpxml=True,
    )

    out_dir = tmp_path / "out"
    result = run_pipeline(
        input_path=audio,
        profile=profile,
        output_dir=out_dir,
        settings_store=store,
        secret_store=secrets,
        groq_client=_FakeGroqClient(),
        gemini_client=_FakeGeminiClient(),
    )

    assert result.from_cache is False
    assert result.srt_path and result.srt_path.is_file()
    assert result.raw_srt_path and result.raw_srt_path.is_file()
    assert result.txt_path and result.txt_path.is_file()
    assert result.fcpxml_path and result.fcpxml_path.is_file()
    assert "Final Cut Pro로 바로 열어요" in result.srt_path.read_text(encoding="utf-8").replace("\n", " ")
    assert "파이널 컷 프로로 바로 열어요" in result.raw_srt_path.read_text(encoding="utf-8")
    assert '<fcpxml version="1.11">' in result.fcpxml_path.read_text(encoding="utf-8")
