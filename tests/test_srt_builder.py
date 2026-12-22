"""SRT/TXT 생성, 기호 일괄 지우기, 줄바꿈, 겹침 보정 단위 테스트."""

from __future__ import annotations

from pathlib import Path

from fcp_subtitler.core.models import SubtitleProfile, SubtitleSegment
from fcp_subtitler.core.srt_builder import (
    apply_symbol_removal,
    build_srt_content,
    normalize_segments,
    wrap_subtitle_lines,
    write_srt,
    write_txt,
)


def test_apply_symbol_removal() -> None:
    text = '안녕하세요, 오늘은 "자막 생성기"를 테스트해 볼게요. - 정말 쉬워요!'
    cleaned = apply_symbol_removal(text, ', . - "')
    assert cleaned == "안녕하세요 오늘은 자막 생성기를 테스트해 볼게요 정말 쉬워요!"


def test_wrap_subtitle_lines_two_lines() -> None:
    text = "인텔 맥북에서도 발열 없이 빠르게 자막을 만들 수 있습니다"
    wrapped = wrap_subtitle_lines(text, max_chars=20, max_lines=2, count_spaces=True)
    lines = wrapped.splitlines()
    assert len(lines) == 2
    assert all("  " not in line for line in lines)


def test_normalize_segments_filters_empty_and_fixes_overlap() -> None:
    profile = SubtitleProfile(
        remove_symbols=True,
        symbols_to_remove=", .",
        min_duration_ms=700,
        min_gap_ms=40,
        global_offset_ms=100,
    )
    segments = [
        SubtitleSegment(id=1, start_ms=0, end_ms=2000, text="첫 문장입니다."),
        SubtitleSegment(id=2, start_ms=1900, end_ms=3000, text="..."),  # 기호 제거 후 빈 줄 -> 삭제
        SubtitleSegment(id=3, start_ms=1980, end_ms=3500, text="둘째 문장, 입니다."),
    ]
    normalized = normalize_segments(segments, profile)
    assert len(normalized) == 2
    assert [s.id for s in normalized] == [1, 2]
    assert normalized[0].text == "첫 문장입니다"
    assert normalized[1].text == "둘째 문장 입니다"
    assert normalized[0].end_ms + 40 <= normalized[1].start_ms


def test_write_srt_utf8_no_bom_and_write_txt(tmp_path: Path) -> None:
    segments = [
        SubtitleSegment(id=1, start_ms=1234, end_ms=3456, text="첫 번째 자막"),
        SubtitleSegment(id=2, start_ms=4000, end_ms=6500, text="두 번째\n자막"),
    ]
    srt_text = build_srt_content(segments)
    assert "00:00:01,234 --> 00:00:03,456" in srt_text
    assert "00:00:04,000 --> 00:00:06,500" in srt_text

    srt_file = write_srt(segments, tmp_path / "out.srt")
    raw_bytes = srt_file.read_bytes()
    assert not raw_bytes.startswith(b"\xef\xbb\xbf")  # BOM 없음 검증

    txt_file = write_txt(segments, tmp_path / "out.txt")
    assert txt_file.read_text(encoding="utf-8") == "첫 번째 자막\n두 번째 자막\n"
