"""Gemini 교정 ID 매핑, 타임스탬프 불변성, 폴백 및 프롬프트 조립 단위 테스트."""

from __future__ import annotations

import json
from types import SimpleNamespace

from fcp_subtitler.core.llm_gemini import build_system_instruction, proofread_segments
from fcp_subtitler.core.models import (
    GlossaryEntry,
    ProofreadBatchResponse,
    ProofreadItem,
    SubtitleProfile,
    SubtitleSegment,
    WordToken,
)


class _FakeGeminiClient:
    def __init__(self, responses):
        self._responses = list(responses)
        self.calls = []
        self.models = self

    def generate_content(self, *, model, contents, config):
        self.calls.append({"model": model, "contents": json.loads(contents), "config": config})
        resp = self._responses.pop(0)
        if isinstance(resp, Exception):
            raise resp
        return resp


def test_build_system_instruction_includes_custom_rules() -> None:
    profile = SubtitleProfile(
        remove_fillers=True,
        filler_words=["음", "어"],
        proofread_level="polish",
        max_chars_per_line=18,
        custom_instruction="해요체를 유지하세요.",
    )
    glossary = [GlossaryEntry(source="그록", target="Groq", note="API 이름")]
    prompt = build_system_instruction(profile, glossary)

    assert "음, 어" in prompt
    assert "18자" in prompt
    assert "해요체를 유지하세요." in prompt
    assert "'그록' → 'Groq'" in prompt
    assert "윤문 교정" in prompt


def test_proofread_preserves_timestamps_and_falls_back_missing_id() -> None:
    segments = [
        SubtitleSegment(
            id=1,
            start_ms=100,
            end_ms=2100,
            text="안녕하세요 파이널 컷입니다",
            words=[WordToken(text="안녕하세요", start_ms=100, end_ms=600)],
        ),
        SubtitleSegment(id=2, start_ms=2200, end_ms=4200, text="음 이건 추임새 포함"),
        SubtitleSegment(id=3, start_ms=4300, end_ms=5000, text="음..."),
    ]
    # ID 2는 의도적으로 누락시켜 원본 폴백 동작 확인, ID 3은 추임새 제거("") 확인
    fake_resp = SimpleNamespace(
        parsed=ProofreadBatchResponse(
            items=[
                ProofreadItem(id=1, text="안녕하세요 Final Cut Pro입니다"),
                ProofreadItem(id=3, text=""),
            ]
        ),
        text=None,
    )
    client = _FakeGeminiClient([fake_resp])
    profile = SubtitleProfile(batch_size=50)

    updated, warnings = proofread_segments(segments, profile, client=client)

    assert len(updated) == 3
    # 타임스탬프와 단어 토큰 불변 검증
    assert updated[0].start_ms == 100 and updated[0].end_ms == 2100
    assert updated[0].words == segments[0].words
    assert updated[0].text == "안녕하세요 Final Cut Pro입니다"
    assert updated[0].raw_text == "안녕하세요 파이널 컷입니다"
    # 누락된 ID 2는 원본 텍스트 폴백
    assert updated[1].text == "음 이건 추임새 포함"
    assert any("누락 ID [2]" in w for w in warnings)
    # ID 3은 빈 문자열 유지
    assert updated[2].text == ""
    assert updated[2].raw_text == "음..."


def test_proofread_batch_failure_falls_back_to_original() -> None:
    segments = [
        SubtitleSegment(id=1, start_ms=0, end_ms=1000, text="원본 텍스트 1"),
        SubtitleSegment(id=2, start_ms=1100, end_ms=2100, text="원본 텍스트 2"),
    ]
    client = _FakeGeminiClient([RuntimeError("timeout")])
    profile = SubtitleProfile(batch_size=50)

    updated, warnings = proofread_segments(segments, profile, client=client, max_retries=0)
    assert [s.text for s in updated] == ["원본 텍스트 1", "원본 텍스트 2"]
    assert len(warnings) == 1
    assert "원본 텍스트 유지" in warnings[0]


def test_proofread_503_fast_fallback_skips_retries() -> None:
    segments = [
        SubtitleSegment(id=1, start_ms=0, end_ms=1000, text="원본 A"),
        SubtitleSegment(id=2, start_ms=1100, end_ms=2100, text="원본 B"),
    ]
    client = _FakeGeminiClient([RuntimeError("503 UNAVAILABLE: high demand")])
    profile = SubtitleProfile(batch_size=50)

    updated, warnings = proofread_segments(segments, profile, client=client, max_retries=2)
    # 503 혼잡 오류는 재시도 없이 1회 호출 후 즉시 원본으로 폴백해야 함
    assert len(client.calls) == 1
    assert [s.text for s in updated] == ["원본 A", "원본 B"]
    assert any("응답 지연/혼잡" in w for w in warnings)


def test_proofread_consecutive_timeouts_short_circuit_remaining_batches() -> None:
    segments = [
        SubtitleSegment(id=i, start_ms=i * 1000, end_ms=i * 1000 + 800, text=f"세그먼트 {i}")
        for i in range(1, 36)
    ]
    # batch_size=10 → 총 4개 배치. 1~2배치 연속 타임아웃 시 3~4배치는 호출 없이 즉시 폴백
    client = _FakeGeminiClient(
        [
            TimeoutError("request timed out"),
            RuntimeError("503 UNAVAILABLE"),
            RuntimeError("should not be called"),
            RuntimeError("should not be called"),
        ]
    )
    profile = SubtitleProfile(batch_size=10)

    updated, warnings = proofread_segments(segments, profile, client=client, max_retries=2)
    assert len(client.calls) == 2
    assert len(updated) == 35
    assert [s.text for s in updated] == [s.text for s in segments]
    assert any("남은 배치(3~4/4)" in w for w in warnings)
