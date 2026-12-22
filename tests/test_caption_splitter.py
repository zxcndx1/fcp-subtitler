"""경량 스마트 자막 분할 엔진(4모드·한국어 규칙·보호 구문·프리셋) 단위 테스트."""

from __future__ import annotations

from fcp_subtitler.core.caption_splitter import (
    CUSTOM_PRESET_NAME,
    apply_preset_to_profile,
    split_segments,
)
from fcp_subtitler.core.models import SubtitleProfile, SubtitleSegment, WordToken


def test_apply_preset_to_profile() -> None:
    base = SubtitleProfile()
    shorts = apply_preset_to_profile(base, "숏폼 (Shorts)")
    assert shorts.preset_name == "숏폼 (Shorts)"
    assert shorts.max_chars_per_line == 12
    assert shorts.max_lines == 1

    custom = apply_preset_to_profile(base, "존재하지 않는 프리셋")
    assert custom.preset_name == CUSTOM_PRESET_NAME


def test_split_standard_keeps_segments() -> None:
    segs = [
        SubtitleSegment(id=5, start_ms=0, end_ms=3000, text="문장 그대로 유지합니다."),
        SubtitleSegment(id=9, start_ms=3100, end_ms=6000, text="두 번째 문장입니다."),
    ]
    profile = SubtitleProfile(split_mode="standard")
    out = split_segments(segs, profile)
    assert [s.id for s in out] == [1, 2]
    assert [s.text for s in out] == [s.text for s in segs]


def test_split_word_mode_uses_word_timestamps_and_protects_phrases() -> None:
    segs = [
        SubtitleSegment(
            id=1,
            start_ms=0,
            end_ms=2000,
            text="오늘은 Final Cut Pro 사용법",
            words=[
                WordToken(text="오늘은", start_ms=0, end_ms=400),
                WordToken(text="Final", start_ms=450, end_ms=700),
                WordToken(text="Cut", start_ms=750, end_ms=1000),
                WordToken(text="Pro", start_ms=1050, end_ms=1350),
                WordToken(text="사용법", start_ms=1400, end_ms=2000),
            ],
        )
    ]
    profile = SubtitleProfile(split_mode="word")
    out = split_segments(segs, profile)
    texts = [s.text for s in out]
    # 보호 구문 Final Cut Pro가 쪼개지지 않고 하나의 토큰으로 유지되어야 함
    assert texts == ["오늘은", "Final Cut Pro", "사용법"]
    assert out[1].start_ms == 450
    assert out[1].end_ms == 1350


def test_split_smart_prefers_korean_ending_and_merges_orphan() -> None:
    segs = [
        SubtitleSegment(
            id=1,
            start_ms=0,
            end_ms=7000,
            text="안녕하세요 오늘 정말 유용한 기능을 소개해 드릴게요. 바로 시작합니다. 네",
        )
    ]
    profile = SubtitleProfile(
        split_mode="smart",
        max_chars_per_line=15,
        min_chars_per_line=3,
        max_lines=2,
        max_duration_ms=5500,
        split_flex=3,
    )
    out = split_segments(segs, profile)
    assert len(out) >= 2
    assert "드릴게요." in out[0].text
    # 외톨이 단어("네", 1자 < min_chars_per_line=3)는 직전 블록에 병합되어야 함
    assert all(len(s.text.strip()) >= 3 for s in out)
    assert [s.id for s in out] == list(range(1, len(out) + 1))


def test_split_timeline_fixed_interval() -> None:
    segs = [
        SubtitleSegment(
            id=1,
            start_ms=0,
            end_ms=6000,
            text="하나 둘 셋 넷 다섯 여섯 일곱 여덟 아홉 열",
        )
    ]
    profile = SubtitleProfile(split_mode="timeline", timeline_interval_ms=2000)
    out = split_segments(segs, profile)
    assert len(out) >= 2
    assert out[0].start_ms == 0
    assert out[-1].end_ms == 6000
