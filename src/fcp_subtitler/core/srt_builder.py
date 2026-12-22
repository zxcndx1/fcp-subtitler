"""Final Cut Pro 호환 UTF-8 SRT 및 대본 TXT 직렬화 모듈."""

from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path

import srt

from fcp_subtitler.core.models import SubtitleProfile, SubtitleSegment


def _measure_len(text: str, count_spaces: bool) -> int:
    return len(text) if count_spaces else len(text.replace(" ", ""))


def apply_symbol_removal(text: str, symbols: str) -> str:
    """사용자 지정 기호 문자열을 일괄 제거하고 연속 공백을 정리한다.

    `symbols`가 `", . - \""`처럼 공백으로 구분된 형태든 `",.-"`처럼 붙여 쓴 형태든
    개별 문자/기호 토큰을 안전하게 제거한다.
    """
    if not text or not symbols:
        return text.strip()

    tokens = [tok for tok in symbols.split() if tok]
    if not tokens:
        return text.strip()

    result = text
    for tok in tokens:
        result = result.replace(tok, "")
    result = re.sub(r"[ \t]{2,}", " ", result)
    return result.strip()


def wrap_subtitle_lines(
    text: str,
    max_chars: int,
    max_lines: int = 2,
    count_spaces: bool = True,
) -> str:
    """어절 단위로 자연스러운 줄바꿈을 적용한다."""
    normalized = " ".join(text.replace("\n", " ").split())
    if not normalized or max_lines <= 1:
        return normalized

    if _measure_len(normalized, count_spaces) <= max_chars:
        return normalized

    words = normalized.split(" ")
    if len(words) == 1:
        return normalized

    if max_lines == 2:
        # 두 줄 길이 균형이 가장 좋은 어절 분할점을 탐색
        best_idx = 1
        best_score: tuple[int, int] | None = None
        for idx in range(1, len(words)):
            left = " ".join(words[:idx])
            right = " ".join(words[idx:])
            left_len = _measure_len(left, count_spaces)
            right_len = _measure_len(right, count_spaces)
            overflow = max(0, left_len - max_chars) + max(0, right_len - max_chars)
            diff = abs(left_len - right_len)
            score = (overflow, diff)
            if best_score is None or score < best_score:
                best_score = score
                best_idx = idx
        return "\n".join([" ".join(words[:best_idx]), " ".join(words[best_idx:])])

    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if _measure_len(candidate, count_spaces) <= max_chars or len(lines) >= max_lines - 1:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return "\n".join(lines)


def normalize_segments(
    segments: list[SubtitleSegment],
    profile: SubtitleProfile,
    *,
    apply_wrapping: bool = True,
    apply_symbols: bool = True,
) -> list[SubtitleSegment]:
    """싱크 오프셋, 기호 일괄 제거, 빈 줄 필터링, 최소 노출/간격 보정, 1..N 재정렬을 수행한다."""
    cleaned: list[SubtitleSegment] = []

    for seg in segments:
        text = seg.text.strip()
        if apply_symbols and profile.remove_symbols and profile.symbols_to_remove:
            text = apply_symbol_removal(text, profile.symbols_to_remove)
        if not text:
            continue

        if apply_wrapping:
            text = wrap_subtitle_lines(
                text,
                max_chars=profile.max_chars_per_line,
                max_lines=profile.max_lines,
                count_spaces=profile.count_spaces,
            )

        start_ms = max(0, seg.start_ms + profile.global_offset_ms)
        end_ms = max(start_ms + max(100, profile.min_duration_ms), seg.end_ms + profile.global_offset_ms)

        cleaned.append(
            seg.model_copy(
                update={
                    "start_ms": start_ms,
                    "end_ms": end_ms,
                    "text": text,
                }
            )
        )

    # 타임코드 순 정렬 및 자막 간 최소 간격(min_gap_ms) 겹침 보정
    cleaned.sort(key=lambda s: (s.start_ms, s.end_ms))
    gap_ms = max(0, profile.min_gap_ms)
    for idx in range(len(cleaned) - 1):
        cur = cleaned[idx]
        nxt = cleaned[idx + 1]
        if cur.end_ms + gap_ms > nxt.start_ms:
            adjusted_end = nxt.start_ms - gap_ms
            if adjusted_end > cur.start_ms + 100:
                cleaned[idx] = cur.model_copy(update={"end_ms": adjusted_end})
            else:
                # 앞 세그먼트를 무리하게 줄이지 않고 뒷 세그먼트 시작을 밀어 겹침 방지
                new_start = cur.end_ms + gap_ms
                new_end = max(new_start + 100, nxt.end_ms)
                cleaned[idx + 1] = nxt.model_copy(update={"start_ms": new_start, "end_ms": new_end})

    # 순차 인덱스(1..N) 재정렬
    return [seg.model_copy(update={"id": idx}) for idx, seg in enumerate(cleaned, start=1)]


def build_srt_content(segments: list[SubtitleSegment]) -> str:
    """표준 SubRip(.srt) 문자열을 생성한다."""
    items: list[srt.Subtitle] = []
    for idx, seg in enumerate(segments, start=1):
        text = seg.text.strip()
        if not text:
            continue
        start_td = timedelta(milliseconds=max(0, seg.start_ms))
        end_td = timedelta(milliseconds=max(seg.start_ms + 100, seg.end_ms))
        items.append(
            srt.Subtitle(
                index=idx,
                start=start_td,
                end=end_td,
                content=text,
            )
        )
    return srt.compose(items)


def write_srt(segments: list[SubtitleSegment], output_path: Path) -> Path:
    """BOM 없는 UTF-8 `.srt` 파일을 저장하고 경로를 반환한다."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    content = build_srt_content(segments)
    output_path.write_text(content, encoding="utf-8")
    return output_path


def write_txt(segments: list[SubtitleSegment], output_path: Path) -> Path:
    """타임코드 없는 순수 대본(`.txt`) 파일을 저장한다."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [seg.text.replace("\n", " ").strip() for seg in segments if seg.text.strip()]
    output_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return output_path
