"""순수 Python 경량 자막 분할 엔진 (`표준` / `단어별` / `스마트` / `타임라인`).

Intel Mac CPU 부담을 최소화하기 위해 무거운 NLP 모델 없이
한국어 어미·조사 규칙, 보호 구문, 단어 타임스탬프만으로 빠르게 분할합니다.
"""

from __future__ import annotations

import re

from fcp_subtitler.core.models import SubtitleProfile, SubtitleSegment, WordToken

# Whisper Auto Captions 벤치마킹 기반 4대 스마트 프리셋
SMART_PRESETS: dict[str, dict[str, int | str]] = {
    "내추럴 (Natural)": {
        "max_chars_per_line": 22,
        "min_chars_per_line": 4,
        "max_lines": 2,
        "max_duration_ms": 5000,
        "split_flex": 6,
    },
    "숏폼 (Shorts)": {
        "max_chars_per_line": 12,
        "min_chars_per_line": 2,
        "max_lines": 1,
        "max_duration_ms": 2500,
        "split_flex": 3,
    },
    "표준 (Standard)": {
        "max_chars_per_line": 20,
        "min_chars_per_line": 3,
        "max_lines": 2,
        "max_duration_ms": 5000,
        "split_flex": 5,
    },
    "영화 (Cinematic)": {
        "max_chars_per_line": 28,
        "min_chars_per_line": 5,
        "max_lines": 2,
        "max_duration_ms": 6500,
        "split_flex": 8,
    },
}

CUSTOM_PRESET_NAME = "사용자 지정"

# 한국어 종결어미 (최우선 분할 경계)
KOREAN_FINAL_ENDINGS: tuple[str, ...] = (
    "습니다",
    "습니까",
    "됩니다",
    "합니다",
    "거든요",
    "잖아요",
    "니다",
    "어요",
    "아요",
    "네요",
    "해요",
    "게요",
    "군요",
    "거야",
    "이야",
    "에요",
    "예요",
    "했다",
    "한다",
    "였다",
    "었다",
    "았다",
)

# 한국어 연결어미 (차순위 자연스러운 호흡 분할 경계)
KOREAN_CONNECTIVE_ENDINGS: tuple[str, ...] = (
    "으면서",
    "으려고",
    "면서",
    "지만",
    "는데",
    "어서",
    "아서",
    "려고",
    "다가",
    "거나",
    "든지",
    "도록",
)

# 단독 조사 (분리 시 가독성 저하 -> 페널티)
KOREAN_PARTICLES: frozenset[str] = frozenset(
    {"은", "는", "이", "가", "을", "를", "에", "에서", "으로", "로", "와", "과", "도", "만", "까지", "부터"}
)

# 다음 어절과 붙어 있어야 자연스러운 관형/수식 접착어
KOREAN_GLUE_WORDS: frozenset[str] = frozenset(
    {"하는", "되는", "있는", "없는", "같은", "보는", "받는", "이런", "저런", "그런", "정말", "너무", "아주"}
)

# 공백을 포함하지만 분리되지 않아야 하는 대표 영문 보호 구문
PROTECTED_PHRASES: tuple[str, ...] = (
    "Final Cut Pro",
    "MacBook Pro",
    "MacBook Air",
    "Apple Silicon",
    "Whisper AI",
    "Google Gemini",
)

_SPACE_SENTINEL = "\u00a0"


def apply_preset_to_profile(profile: SubtitleProfile, preset_name: str) -> SubtitleProfile:
    """프리셋 이름을 프로필에 적용해 새 `SubtitleProfile`을 반환한다."""
    cfg = SMART_PRESETS.get(preset_name)
    if cfg is None:
        return profile.model_copy(update={"preset_name": CUSTOM_PRESET_NAME})
    return profile.model_copy(
        update={
            "preset_name": preset_name,
            "max_chars_per_line": int(cfg["max_chars_per_line"]),
            "min_chars_per_line": int(cfg["min_chars_per_line"]),
            "max_lines": int(cfg["max_lines"]),
            "max_duration_ms": int(cfg["max_duration_ms"]),
            "split_flex": int(cfg["split_flex"]),
        }
    )


def _measure_text(text: str, count_spaces: bool) -> int:
    clean = text.replace(_SPACE_SENTINEL, " ").replace("\n", " ")
    return len(clean) if count_spaces else len(clean.replace(" ", ""))


def _protect_phrases(text: str) -> str:
    protected = text
    # 긴 구문부터 치환해 부분 충돌 방지
    for phrase in sorted(PROTECTED_PHRASES, key=len, reverse=True):
        pattern = re.compile(re.escape(phrase), re.IGNORECASE)
        protected = pattern.sub(lambda m: m.group(0).replace(" ", _SPACE_SENTINEL), protected)
    return protected


def _restore_phrases(text: str) -> str:
    return text.replace(_SPACE_SENTINEL, " ")


def _tokenize_with_protection(text: str) -> list[str]:
    normalized = " ".join(text.replace("\n", " ").split())
    if not normalized:
        return []
    protected = _protect_phrases(normalized)
    return protected.split(" ")


def _clean_word(word: str) -> str:
    return word.replace(_SPACE_SENTINEL, " ").rstrip(".,!?…\"'”’)")


def _split_boundary_score(current_word: str, next_word: str | None) -> int:
    """`current_word` 직후에서 자막을 끊을 때의 적합도 점수 (높을수록 자연스러운 분할점)."""
    raw_cur = current_word.replace(_SPACE_SENTINEL, " ")
    bare_cur = _clean_word(current_word)

    score = 0
    if raw_cur.endswith((".", "!", "?", "…")):
        score += 10
    elif raw_cur.endswith((",", ";", ":")):
        score += 5

    if any(bare_cur.endswith(end) for end in KOREAN_FINAL_ENDINGS):
        score += 8
    elif any(bare_cur.endswith(end) for end in KOREAN_CONNECTIVE_ENDINGS):
        score += 4

    if bare_cur in KOREAN_GLUE_WORDS:
        score -= 6

    if next_word is not None:
        bare_next = _clean_word(next_word)
        if bare_next in KOREAN_PARTICLES:
            score -= 8

    return score


def _build_token_timings(
    tokens: list[str],
    seg_start_ms: int,
    seg_end_ms: int,
    raw_words: list[WordToken],
) -> list[tuple[str, int, int]]:
    """보호 구문이 적용된 토큰에 시작/종료 타임스탬프를 매핑한다."""
    if not tokens:
        return []
    total_dur = max(100, seg_end_ms - seg_start_ms)

    # raw_words가 있고 모든 토큰을 단순 분할 없이 대략 대응할 수 있는 경우 사용
    if raw_words:
        expanded_raw: list[WordToken] = []
        for w in raw_words:
            parts = w.text.strip().split()
            if len(parts) == 1:
                expanded_raw.append(w)
            elif parts:
                span = max(1, w.end_ms - w.start_ms)
                step = span / len(parts)
                for i, p in enumerate(parts):
                    expanded_raw.append(
                        WordToken(
                            text=p,
                            start_ms=w.start_ms + int(round(i * step)),
                            end_ms=w.start_ms + int(round((i + 1) * step)),
                        )
                    )
        # 보호 구문을 고려해 raw 단어 개수를 합산 소비할 수 있으면 정확 타임스탬프 활용
        total_parts = sum(len(t.split(_SPACE_SENTINEL)) for t in tokens)
        if len(expanded_raw) == total_parts:
            result: list[tuple[str, int, int]] = []
            cursor = 0
            for tok in tokens:
                span_len = len(tok.split(_SPACE_SENTINEL))
                s_ms = expanded_raw[cursor].start_ms
                e_ms = expanded_raw[cursor + span_len - 1].end_ms
                result.append((tok, max(seg_start_ms, s_ms), max(s_ms + 50, e_ms)))
                cursor += span_len
            return result

    # 글자 수 비례 타임스탬프 계산 (Gemini 교정 후 단어 수가 달라진 경우)
    weights = [max(1, len(_restore_phrases(t))) for t in tokens]
    weight_sum = sum(weights)
    result = []
    acc = 0
    for tok, w in zip(tokens, weights, strict=True):
        s_ms = seg_start_ms + int(round((acc / weight_sum) * total_dur))
        acc += w
        e_ms = seg_start_ms + int(round((acc / weight_sum) * total_dur))
        if e_ms <= s_ms:
            e_ms = s_ms + 50
        result.append((tok, s_ms, e_ms))
    return result


def _split_word_mode(seg: SubtitleSegment) -> list[SubtitleSegment]:
    tokens = _tokenize_with_protection(seg.text)
    if len(tokens) <= 1:
        return [seg]
    timings = _build_token_timings(tokens, seg.start_ms, seg.end_ms, seg.words)
    return [
        SubtitleSegment(
            id=seg.id,
            start_ms=s_ms,
            end_ms=e_ms,
            text=_restore_phrases(tok),
            raw_text=seg.raw_text,
        )
        for tok, s_ms, e_ms in timings
    ]


def _split_smart_mode(seg: SubtitleSegment, profile: SubtitleProfile) -> list[SubtitleSegment]:
    tokens = _tokenize_with_protection(seg.text)
    if len(tokens) <= 1:
        return [seg]

    max_total_chars = max(6, profile.max_chars_per_line * profile.max_lines)
    soft_limit = max_total_chars + max(0, profile.split_flex)
    min_chars = max(1, profile.min_chars_per_line)
    max_duration_ms = max(500, profile.max_duration_ms)

    full_len = _measure_text(" ".join(tokens), profile.count_spaces)
    duration_ms = max(0, seg.end_ms - seg.start_ms)
    if full_len <= soft_limit and duration_ms <= max_duration_ms:
        # 세그먼트 전체가 이미 허용 범위 안이라도 내부에 명확한 종결어미가 두 문장 이상 있으면 분리 고려
        has_mid_final = any(
            _split_boundary_score(tokens[i], tokens[i + 1]) >= 8 for i in range(len(tokens) - 1)
        )
        if not has_mid_final:
            return [seg]

    timings = _build_token_timings(tokens, seg.start_ms, seg.end_ms, seg.words)
    chunks: list[list[tuple[str, int, int]]] = []
    start_idx = 0
    n = len(timings)

    while start_idx < n:
        end_idx = start_idx
        while end_idx < n:
            candidate_text = " ".join(t[0] for t in timings[start_idx : end_idx + 1])
            cand_len = _measure_text(candidate_text, profile.count_spaces)
            cand_dur = timings[end_idx][2] - timings[start_idx][1]
            if end_idx > start_idx and (cand_len > soft_limit or cand_dur > max_duration_ms):
                break
            end_idx += 1

        if end_idx >= n:
            # 마지막 남은 청크 내부에 강한 종결어미 경계가 있으면 2개로 분리해 가독성 향상
            last_slice = timings[start_idx:n]
            split_at = _find_strong_sentence_break(last_slice, min_chars, profile.count_spaces)
            if split_at is not None:
                chunks.append(last_slice[:split_at])
                chunks.append(last_slice[split_at:])
            else:
                chunks.append(last_slice)
            break

        # [start_idx + 1 .. end_idx] 구간에서 점수가 가장 높은 분할 지점을 선택
        best_cut = end_idx
        best_val = -10_000
        for cut in range(start_idx + 1, end_idx + 1):
            left_text = " ".join(t[0] for t in timings[start_idx:cut])
            left_len = _measure_text(left_text, profile.count_spaces)
            if left_len < min_chars and cut < end_idx:
                continue
            b_score = _split_boundary_score(timings[cut - 1][0], timings[cut][0])
            # max_total_chars 근처일수록 보너스 부여
            fill_bonus = 2 if left_len >= max(min_chars, int(max_total_chars * 0.55)) else 0
            over_penalty = -3 if left_len > max_total_chars else 0
            total_score = b_score + fill_bonus + over_penalty
            if total_score > best_val or (total_score == best_val and cut > best_cut):
                best_val = total_score
                best_cut = cut

        chunks.append(timings[start_idx:best_cut])
        start_idx = best_cut

    # 외톨이 단어(min_chars 미만) 보정: 직전 블록에 병합
    merged_chunks: list[list[tuple[str, int, int]]] = []
    for chunk in chunks:
        chunk_text = " ".join(t[0] for t in chunk)
        if merged_chunks and _measure_text(chunk_text, profile.count_spaces) < min_chars:
            merged_chunks[-1].extend(chunk)
        else:
            merged_chunks.append(list(chunk))

    return [
        SubtitleSegment(
            id=seg.id,
            start_ms=chunk[0][1],
            end_ms=max(chunk[0][1] + 100, chunk[-1][2]),
            text=_restore_phrases(" ".join(t[0] for t in chunk)),
            raw_text=seg.raw_text,
        )
        for chunk in merged_chunks
        if chunk
    ]


def _find_strong_sentence_break(
    items: list[tuple[str, int, int]],
    min_chars: int,
    count_spaces: bool,
) -> int | None:
    if len(items) < 2:
        return None
    for idx in range(1, len(items)):
        score = _split_boundary_score(items[idx - 1][0], items[idx][0])
        if score >= 8:
            left_len = _measure_text(" ".join(t[0] for t in items[:idx]), count_spaces)
            right_len = _measure_text(" ".join(t[0] for t in items[idx:]), count_spaces)
            if left_len >= min_chars and right_len >= min_chars:
                return idx
    return None


def _split_timeline_mode(seg: SubtitleSegment, interval_ms: int) -> list[SubtitleSegment]:
    tokens = _tokenize_with_protection(seg.text)
    if len(tokens) <= 1:
        return [seg]
    step_ms = max(500, interval_ms)
    if (seg.end_ms - seg.start_ms) <= step_ms:
        return [seg]

    timings = _build_token_timings(tokens, seg.start_ms, seg.end_ms, seg.words)
    chunks: list[list[tuple[str, int, int]]] = []
    bucket: list[tuple[str, int, int]] = []
    bucket_start = timings[0][1]

    for tok, s_ms, e_ms in timings:
        if bucket and (e_ms - bucket_start) > step_ms:
            chunks.append(bucket)
            bucket = [(tok, s_ms, e_ms)]
            bucket_start = s_ms
        else:
            bucket.append((tok, s_ms, e_ms))
    if bucket:
        chunks.append(bucket)

    return [
        SubtitleSegment(
            id=seg.id,
            start_ms=chunk[0][1],
            end_ms=max(chunk[0][1] + 100, chunk[-1][2]),
            text=_restore_phrases(" ".join(t[0] for t in chunk)),
            raw_text=seg.raw_text,
        )
        for chunk in chunks
    ]


def split_segments(
    segments: list[SubtitleSegment],
    profile: SubtitleProfile,
) -> list[SubtitleSegment]:
    """`profile.split_mode`에 따라 자막 세그먼트를 분할하고 1..N 인덱스를 재부여한다."""
    if not segments:
        return []

    mode = profile.split_mode
    if mode == "standard":
        return [seg.model_copy(update={"id": idx}) for idx, seg in enumerate(segments, start=1)]

    result: list[SubtitleSegment] = []
    for seg in segments:
        if not seg.text.strip():
            continue
        if mode == "word":
            result.extend(_split_word_mode(seg))
        elif mode == "smart":
            result.extend(_split_smart_mode(seg, profile))
        elif mode == "timeline":
            result.extend(_split_timeline_mode(seg, profile.timeline_interval_ms))
        else:
            result.append(seg)

    return [seg.model_copy(update={"id": idx}) for idx, seg in enumerate(result, start=1)]
