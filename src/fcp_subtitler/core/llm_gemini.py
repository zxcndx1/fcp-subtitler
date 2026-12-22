"""Google Gemini API (`google-genai`) 기반 타임스탬프 불변 JSON 배치 교정기."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Any

from google import genai
from google.genai import types

from fcp_subtitler.core.models import (
    GlossaryEntry,
    ProofreadBatchResponse,
    SubtitleProfile,
    SubtitleSegment,
)

PROOFREAD_LEVEL_GUIDE = {
    "minimal": "최소 교정: 명백한 오탈자와 띄어쓰기만 수정하고 화자의 실제 어투·구어체 표현을 최대한 유지하세요.",
    "standard": "표준 교정: 오탈자, 띄어쓰기, 문맥상 잘못 인식된 단어/고유명사를 자연스럽게 교정하되 화자의 말투는 보존하세요.",
    "polish": "윤문 교정: 오탈자·고유명사 교정에 더해 중복 표현이나 어색한 구어 습관을 간결한 영상 자막체로 정돈하세요.",
}


def build_system_instruction(profile: SubtitleProfile, glossary: list[GlossaryEntry]) -> str:
    """사용자 커스텀 설정(`SubtitleProfile`)과 용어집을 반영한 시스템 프롬프트를 조립한다."""
    lines = [
        "당신은 영상 편집용 한국어/다국어 자막 교정 전문가입니다.",
        "Whisper 음성 인식 결과를 문맥에 맞게 교정하여 JSON으로 반환합니다.",
        "",
        "[절대 준수 규칙]",
        "1. 입력으로 주어진 각 항목의 `id`를 절대 변경, 병합, 분할, 삭제하지 마세요.",
        "2. 출력 `items` 배열에는 입력된 모든 `id`가 빠짐없이 1:1로 포함되어야 합니다.",
        "3. 타임코드는 별도로 관리되므로 시간 문자열을 생성하지 마세요.",
        "4. `previous_context`는 문맥 참고용 읽기 전용이며 출력에 포함하지 마세요.",
        "5. 세그먼트가 추임새로만 구성되어 삭제해야 하는 경우 해당 `id`의 `text`를 빈 문자열(\"\")로 반환하세요.",
        "",
        f"[교정 강도] {PROOFREAD_LEVEL_GUIDE.get(profile.proofread_level, PROOFREAD_LEVEL_GUIDE['standard'])}",
        f"[권장 길이 참고] 한 줄 약 {profile.max_chars_per_line}자 이내의 자연스러운 문장 호흡을 의식하세요 (최종 줄바꿈은 후처리 엔진이 수행합니다).",
    ]

    if profile.remove_fillers:
        words = ", ".join(w for w in profile.filler_words if w.strip())
        if words:
            lines.append(
                f"[추임새 제거] 문맥상 의미 없는 추임새({words})는 자연스럽게 제거하세요. 의미 있는 단어는 유지하세요."
            )
    else:
        lines.append("[추임새 유지] 화자의 추임새를 임의로 삭제하지 마세요.")

    if glossary:
        lines.append("")
        lines.append("[사용자 용어집 — 우선 표기 규칙]")
        for entry in glossary:
            if entry.source.strip():
                rule = f"- '{entry.source.strip()}' → '{entry.target.strip()}'"
            else:
                rule = f"- 표준 표기: '{entry.target.strip()}'"
            if entry.note.strip():
                rule += f" ({entry.note.strip()})"
            lines.append(rule)

    if profile.custom_instruction.strip():
        lines.append("")
        lines.append("[사용자 추가 지시문]")
        lines.append(profile.custom_instruction.strip())

    return "\n".join(lines)


def _parse_batch_response(response: Any) -> ProofreadBatchResponse:
    parsed = getattr(response, "parsed", None)
    if isinstance(parsed, ProofreadBatchResponse):
        return parsed
    if isinstance(parsed, dict):
        return ProofreadBatchResponse.model_validate(parsed)

    text = getattr(response, "text", None)
    if not text:
        raise ValueError("Gemini 응답 본문이 비어 있습니다.")
    return ProofreadBatchResponse.model_validate_json(text)


def proofread_segments(
    segments: list[SubtitleSegment],
    profile: SubtitleProfile,
    glossary: list[GlossaryEntry] | None = None,
    api_key: str = "",
    client: Any = None,
    max_retries: int = 2,
    progress_cb: Callable[[int, int, str], None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
) -> tuple[list[SubtitleSegment], list[str]]:
    """세그먼트 목록을 배치 단위로 Gemini에 보내 교정하고 `(updated_segments, warnings)`를 반환한다.

    모든 `start_ms` / `end_ms` / `words` 타임스탬프는 불변으로 유지하며,
    누락·오류 발생 시 해당 세그먼트만 원본 텍스트로 안전하게 폴백한다.
    """
    if not segments:
        return [], []

    if not api_key and client is None:
        raise ValueError("GEMINI_API_KEY가 설정되어 있지 않습니다.")

    gemini_client = client or genai.Client(api_key=api_key)
    system_instruction = build_system_instruction(profile, glossary or [])
    batch_size = max(10, int(profile.batch_size))
    warnings: list[str] = []
    updated: list[SubtitleSegment] = []

    total_batches = (len(segments) + batch_size - 1) // batch_size

    for batch_idx in range(total_batches):
        if cancel_check and cancel_check():
            raise InterruptedError("사용자가 작업을 취소했습니다.")
        start_i = batch_idx * batch_size
        end_i = min(len(segments), start_i + batch_size)
        batch = segments[start_i:end_i]
        prev_context = [seg.text for seg in segments[max(0, start_i - 4) : start_i]]

        if progress_cb:
            progress_cb(
                batch_idx + 1,
                total_batches,
                f"Gemini 교정 배치 {batch_idx + 1}/{total_batches} 처리 중...",
            )

        payload = {
            "previous_context": prev_context,
            "items": [{"id": seg.id, "text": seg.text} for seg in batch],
        }
        contents = json.dumps(payload, ensure_ascii=False)

        corrected_map: dict[int, str] = {}
        last_error: Exception | None = None

        for attempt in range(max_retries + 1):
            try:
                config = types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    response_mime_type="application/json",
                    response_schema=ProofreadBatchResponse,
                    temperature=0.1,
                )
                response = gemini_client.models.generate_content(
                    model=profile.gemini_model,
                    contents=contents,
                    config=config,
                )
                batch_result = _parse_batch_response(response)
                corrected_map = {item.id: item.text for item in batch_result.items}
                break
            except Exception as exc:
                last_error = exc
                if attempt < max_retries:
                    time.sleep(1.5 * (attempt + 1))

        if not corrected_map and last_error is not None:
            warnings.append(
                f"배치 {batch_idx + 1}/{total_batches} 교정 실패로 원본 텍스트 유지: {last_error}"
            )

        missing_ids: list[int] = []
        for seg in batch:
            raw_text = seg.raw_text if seg.raw_text is not None else seg.text
            if seg.id in corrected_map:
                new_text = corrected_map[seg.id].strip()
            else:
                new_text = seg.text
                if corrected_map:
                    missing_ids.append(seg.id)
            updated.append(
                seg.model_copy(
                    update={
                        "text": new_text,
                        "raw_text": raw_text,
                    }
                )
            )

        if missing_ids:
            warnings.append(
                f"배치 {batch_idx + 1}/{total_batches} 누락 ID {missing_ids} → 원본 텍스트로 폴백"
            )

    return updated, warnings
