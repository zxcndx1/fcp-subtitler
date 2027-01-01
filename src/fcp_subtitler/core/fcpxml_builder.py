"""Final Cut Pro FPS 프레임 정렬 `.fcpxml` 빌더 및 원클릭 열기 유틸리티."""

from __future__ import annotations

import math
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.dom import minidom

from fcp_subtitler.core.models import ColorRGBA, MotiStyle, MotiTemplateInfo, SubtitleSegment

# Final Cut Pro 기본 내장 Basic Title UID (템플릿 미선택 시 폴백)
DEFAULT_BASIC_TITLE_UID = ".../Titles.localized/Bumper:Opener.localized/Basic Title.localized/Basic Title.moti"
DEFAULT_BASIC_TITLE_NAME = "Basic Title"

# FPS -> (frameDuration numerator, denominator) 유리수 매핑
FPS_RATIONAL_MAP: dict[str, tuple[int, int]] = {
    "23.98": (1001, 24000),
    "24": (100, 2400),
    "25": (100, 2500),
    "29.97": (1001, 30000),
    "30": (100, 3000),
    "50": (100, 5000),
    "59.94": (1001, 60000),
    "60": (100, 6000),
}

# FCPXML format 이름 매핑 (1080p 기준)
FPS_FORMAT_NAME_MAP: dict[str, str] = {
    "23.98": "FFVideoFormat1080p2398",
    "24": "FFVideoFormat1080p24",
    "25": "FFVideoFormat1080p25",
    "29.97": "FFVideoFormat1080p2997",
    "30": "FFVideoFormat1080p30",
    "50": "FFVideoFormat1080p50",
    "59.94": "FFVideoFormat1080p5994",
    "60": "FFVideoFormat1080p60",
}

TIMELINE_START_SECONDS = 3600  # FCP 관례상 01:00:00:00 시작


def _get_rational(fps: str) -> tuple[int, int]:
    return FPS_RATIONAL_MAP.get(fps, FPS_RATIONAL_MAP["30"])


def _frames_to_time_str(frames: int, fps: str) -> str:
    if frames <= 0:
        return "0s"
    num, denom = _get_rational(fps)
    return f"{frames * num}/{denom}s"


def ms_to_frames(ms: int, fps: str) -> int:
    """밀리초 값을 프로젝트 FPS 기준 가장 가까운 정수 프레임으로 변환한다."""
    if ms <= 0:
        return 0
    num, denom = _get_rational(fps)
    seconds = ms / 1000.0
    frame_duration_sec = num / denom
    return max(0, int(round(seconds / frame_duration_sec)))


def ms_to_fcpxml_time(ms: int, fps: str) -> str:
    """밀리초 값을 FCPXML 프레임 정렬 유리수 시간 문자열(예: `100/3000s`, `0s`)로 변환한다."""
    return _frames_to_time_str(ms_to_frames(ms, fps), fps)


def _format_rgba(color: ColorRGBA) -> str:
    return f"{color[0]:.4g} {color[1]:.4g} {color[2]:.4g} {color[3]:.4g}"


def _format_shadow_offset(distance: float, angle_deg: float) -> str:
    rad = math.radians(angle_deg)
    dx = distance * math.cos(rad)
    dy = distance * math.sin(rad)
    return f"{dx:.2f} {dy:.2f}"


def _pretty_xml(root: ET.Element) -> str:
    raw = ET.tostring(root, encoding="utf-8")
    parsed = minidom.parseString(raw)
    body = parsed.toprettyxml(indent="  ", encoding=None)
    # minidom이 붙이는 xml 선언을 제거하고 FCPXML DOCTYPE 헤더와 결합
    lines = body.splitlines()
    if lines and lines[0].startswith("<?xml"):
        lines = lines[1:]
    xml_body = "\n".join(line for line in lines if line.strip())
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n{xml_body}\n'


def build_fcpxml(
    segments: list[SubtitleSegment],
    project_name: str,
    fps: str = "30",
    template: MotiTemplateInfo | None = None,
    style: MotiStyle | None = None,
    width: int = 1920,
    height: int = 1080,
    override_template_style: bool = False,
) -> str:
    """자막 세그먼트와 `.moti` 템플릿을 바탕으로 Final Cut Pro 1.11 호환 FCPXML을 생성한다.

    커스텀 `.moti` 템플릿이 선택된 경우 기본적으로 `<text-style-def>`를 생략해
    템플릿 원본의 폰트·크기·색상·외곽선·그림자·정렬을 그대로 유지한다.
    """
    resolved_fps = fps if fps in FPS_RATIONAL_MAP else "30"
    num, denom = _get_rational(resolved_fps)
    format_name = FPS_FORMAT_NAME_MAP[resolved_fps]
    effect_name = template.name if template else DEFAULT_BASIC_TITLE_NAME
    effect_uid = template.fcp_uid if template else DEFAULT_BASIC_TITLE_UID
    resolved_style = style or MotiStyle()

    # 타임라인 전체 길이(프레임) 계산
    max_end_frame = 0
    clip_timings: list[tuple[SubtitleSegment, int, int]] = []
    prev_end_frame = 0

    for seg in segments:
        text = seg.text.strip()
        if not text:
            continue
        start_f = ms_to_frames(seg.start_ms, resolved_fps)
        end_f = ms_to_frames(seg.end_ms, resolved_fps)
        if start_f < prev_end_frame:
            start_f = prev_end_frame
        if end_f <= start_f:
            end_f = start_f + 1
        clip_timings.append((seg, start_f, end_f))
        prev_end_frame = end_f
        if end_f > max_end_frame:
            max_end_frame = end_f

    total_duration_str = _frames_to_time_str(max_end_frame, resolved_fps)
    tc_start_str = f"{TIMELINE_START_SECONDS * denom}/{denom}s"

    fcpxml = ET.Element("fcpxml", {"version": "1.11"})
    resources = ET.SubElement(fcpxml, "resources")
    ET.SubElement(
        resources,
        "format",
        {
            "id": "r1",
            "name": format_name,
            "frameDuration": f"{num}/{denom}s",
            "width": str(width),
            "height": str(height),
            "colorSpace": "1-1-1 (Rec. 709)",
        },
    )
    ET.SubElement(
        resources,
        "effect",
        {
            "id": "r2",
            "name": effect_name,
            "uid": effect_uid,
        },
    )

    library = ET.SubElement(fcpxml, "library")
    event = ET.SubElement(library, "event", {"name": project_name})
    project = ET.SubElement(event, "project", {"name": project_name})
    sequence = ET.SubElement(
        project,
        "sequence",
        {
            "format": "r1",
            "duration": total_duration_str,
            "tcStart": "0s",
            "tcFormat": "NDF",
            "audioLayout": "stereo",
            "audioRate": "48k",
        },
    )
    spine = ET.SubElement(sequence, "spine")
    gap = ET.SubElement(
        spine,
        "gap",
        {
            "name": "Gap",
            "offset": "0s",
            "start": tc_start_str,
            "duration": total_duration_str,
        },
    )

    for idx, (seg, start_f, end_f) in enumerate(clip_timings, start=1):
        duration_f = max(1, end_f - start_f)
        # 정밀 유리수 오프셋: gap start(3600s) + start_f 프레임
        clip_offset = f"{TIMELINE_START_SECONDS * denom + start_f * num}/{denom}s"
        clip_duration = _frames_to_time_str(duration_f, resolved_fps)
        style_id = f"ts{idx}"
        clip_name = seg.text.replace("\n", " ")[:40]

        title = ET.SubElement(
            gap,
            "title",
            {
                "ref": "r2",
                "lane": "1",
                "offset": clip_offset,
                "name": clip_name,
                "start": f"{TIMELINE_START_SECONDS * denom}/{denom}s",
                "duration": clip_duration,
            },
        )
        text_el = ET.SubElement(title, "text")
        should_emit_style = (template is None) or override_template_style
        if not should_emit_style:
            text_el.text = seg.text
            continue

        run_el = ET.SubElement(text_el, "text-style", {"ref": style_id})
        run_el.text = seg.text

        style_def = ET.SubElement(title, "text-style-def", {"id": style_id})
        style_attrs: dict[str, str] = {
            "font": resolved_style.font_name,
            "fontSize": f"{resolved_style.font_size:.2f}",
            "fontColor": _format_rgba(resolved_style.face_color),
            "alignment": "center",
        }
        if resolved_style.tracking != 0.0:
            style_attrs["tracking"] = f"{resolved_style.tracking:.4f}"
        if resolved_style.outline_enabled and resolved_style.outline_width > 0:
            style_attrs["strokeColor"] = _format_rgba(resolved_style.outline_color)
            style_attrs["strokeWidth"] = f"{resolved_style.outline_width:.2f}"
        if resolved_style.shadow_enabled and resolved_style.shadow_distance > 0:
            style_attrs["shadowColor"] = _format_rgba(resolved_style.shadow_color)
            style_attrs["shadowOffset"] = _format_shadow_offset(
                resolved_style.shadow_distance,
                resolved_style.shadow_angle,
            )
            style_attrs["shadowBlurRadius"] = "3.0"

        ET.SubElement(style_def, "text-style", style_attrs)

    return _pretty_xml(fcpxml)


def write_fcpxml(
    segments: list[SubtitleSegment],
    output_path: Path,
    project_name: str,
    fps: str = "30",
    template: MotiTemplateInfo | None = None,
    style: MotiStyle | None = None,
    override_template_style: bool = False,
) -> Path:
    """FCPXML 문자열을 UTF-8 파일로 저장하고 경로를 반환한다."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    xml_content = build_fcpxml(
        segments=segments,
        project_name=project_name,
        fps=fps,
        template=template,
        style=style,
        override_template_style=override_template_style,
    )
    output_path.write_text(xml_content, encoding="utf-8")
    return output_path


def open_in_final_cut_pro(fcpxml_path: Path) -> bool:
    """생성된 `.fcpxml`을 Final Cut Pro(`com.apple.FinalCut`)로 연다.

    실패 시 Finder에서 파일 위치를 표시(`open -R`)하고 `False`를 반환한다.
    """
    if not fcpxml_path.is_file():
        return False
    try:
        res = subprocess.run(
            ["open", "-b", "com.apple.FinalCut", str(fcpxml_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0:
            return True
    except OSError:
        pass

    try:
        subprocess.run(["open", "-R", str(fcpxml_path)], check=False)
    except OSError:
        pass
    return False
