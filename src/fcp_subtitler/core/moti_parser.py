"""Final Cut Pro Motion 타이틀 템플릿(.moti) 스캔 및 XML 스타일 파서."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from fcp_subtitler.core.models import ColorRGBA, MotiStyle, MotiTemplateInfo

DEFAULT_MOTION_TITLES_DIR = (
    Path.home() / "Movies" / "Motion Templates.localized" / "Titles.localized"
)

# Motion XML 내부 파라미터 이름(영문/한국어 로컬라이징 키 모두 대응)
FONT_SECTION_NAMES = {"서체", "Face", "Font"}
SIZE_NAMES = {"크기", "Size"}
TRACKING_NAMES = {"자간", "Tracking"}
SPACING_NAMES = {"간격", "Spacing"}
OUTLINE_NAMES = {"윤곽", "윤곽선", "Outline"}
SHADOW_NAMES = {"드롭 그림자", "Drop Shadow"}
COLOR_NAMES = {"색상", "Color", "색상 채우기", "Fill Color"}
OPACITY_NAMES = {"불투명도", "Opacity", "불투명도 채우기", "Fill Opacity"}
WIDTH_NAMES = {"너비", "Width"}
DISTANCE_NAMES = {"거리", "Distance"}
ANGLE_NAMES = {"각도", "Angle"}
RED_NAMES = {"빨간색", "Red"}
GREEN_NAMES = {"초록색", "Green"}
BLUE_NAMES = {"파란색", "Blue"}


def _strip_localized(segment: str) -> str:
    return segment[:-10] if segment.endswith(".localized") else segment


def scan_motion_templates(titles_dir: Path | None = None) -> list[MotiTemplateInfo]:
    """Final Cut Pro 타이틀 템플릿 폴더(`Titles.localized`)를 재귀 스캔해 `.moti` 목록을 반환한다."""
    root = titles_dir or DEFAULT_MOTION_TITLES_DIR
    try:
        if not root.is_dir():
            return []
        candidates = sorted(root.rglob("*.moti"))
    except OSError:
        return []

    templates: list[MotiTemplateInfo] = []
    for moti_file in candidates:
        try:
            if not moti_file.is_file():
                continue
        except OSError:
            continue
        # macOS 메타데이터 파일 제외
        if moti_file.name.startswith("._") or "__MACOSX" in moti_file.parts:
            continue

        rel_path = moti_file.relative_to(root)
        category_parts = [_strip_localized(p) for p in rel_path.parts[:-2]]
        category = " / ".join(category_parts) if category_parts else "일반"
        name = _strip_localized(moti_file.stem)
        fcp_uid = f"~/Titles.localized/{rel_path.as_posix()}"

        templates.append(
            MotiTemplateInfo(
                name=name,
                category=category,
                path=str(moti_file),
                fcp_uid=fcp_uid,
            )
        )

    templates.sort(key=lambda t: (t.category.lower(), t.name.lower()))
    return templates


def _safe_float(raw: str | None, default: float) -> float:
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _extract_rgb(param: ET.Element, default: tuple[float, float, float]) -> tuple[float, float, float]:
    """파라미터 하위의 Red/Green/Blue(또는 빨간색/초록색/파란색) 값을 추출한다."""
    r, g, b = default
    for child in param.iter("parameter"):
        name = child.attrib.get("name", "")
        pid = child.attrib.get("id", "")
        if "value" not in child.attrib:
            continue
        val = _safe_float(child.attrib.get("value"), -1.0)
        if val < 0.0:
            continue
        if name in RED_NAMES or (pid == "1" and name in RED_NAMES):
            r = max(0.0, min(1.0, val))
        elif name in GREEN_NAMES or (pid == "2" and name in GREEN_NAMES):
            g = max(0.0, min(1.0, val))
        elif name in BLUE_NAMES or (pid == "3" and name in BLUE_NAMES):
            b = max(0.0, min(1.0, val))
    return (r, g, b)


def _extract_color_rgba(
    container: ET.Element, default: ColorRGBA
) -> ColorRGBA:
    """컨테이너 하위에서 색상(RGB)과 불투명도(Alpha)를 추출한다."""
    rgb: tuple[float, float, float] = (default[0], default[1], default[2])
    alpha = default[3]
    for child in container.findall("parameter"):
        cname = child.attrib.get("name", "")
        if cname in COLOR_NAMES:
            rgb = _extract_rgb(child, rgb)
        elif cname in OPACITY_NAMES and "value" in child.attrib:
            alpha = max(0.0, min(1.0, _safe_float(child.attrib.get("value"), alpha)))
    return (rgb[0], rgb[1], rgb[2], alpha)


def _is_section_enabled(param: ET.Element) -> bool:
    """Motion XML `flags` 또는 하위 유효 속성 존재 여부로 효과 활성 상태를 추정한다."""
    # Motion에서 비활성 섹션은 종종 value="0" 또는 기본 fold 상태이면서 하위 값이 비어 있음
    if param.attrib.get("value") == "0":
        return False
    for child in param.findall("parameter"):
        if "value" in child.attrib and child.attrib.get("name", "") in WIDTH_NAMES | DISTANCE_NAMES | OPACITY_NAMES:
            if _safe_float(child.attrib.get("value"), 0.0) > 0:
                return True
    return False


def _find_style_element(root: ET.Element) -> ET.Element | None:
    """문서 내 메인 텍스트 `<style>` 요소를 찾는다."""
    for elem in root.iter("style"):
        name = elem.attrib.get("name", "")
        if name in {"스타일", "Style"}:
            return elem
    return root.find(".//style")


def parse_moti_style(moti_path: Path) -> MotiStyle:
    """`.moti` XML 파일에서 서체·크기·색상·자간·윤곽선·그림자 스타일 속성을 파싱한다.

    파싱 오류나 누락 필드가 있더라도 기본 `MotiStyle` 값으로 안전하게 폴백한다.
    """
    style = MotiStyle()
    if not moti_path.is_file():
        return style

    try:
        tree = ET.parse(moti_path)
    except (ET.ParseError, OSError):
        return style

    root = tree.getroot()
    style_el = _find_style_element(root)
    if style_el is None:
        return style

    font_name = style.font_name
    font_size = style.font_size
    tracking = style.tracking
    face_color = style.face_color
    outline_enabled = style.outline_enabled
    outline_width = style.outline_width
    outline_color = style.outline_color
    shadow_enabled = style.shadow_enabled
    shadow_distance = style.shadow_distance
    shadow_angle = style.shadow_angle
    shadow_color = style.shadow_color

    for param in style_el.findall("parameter"):
        pname = param.attrib.get("name", "")
        pid = param.attrib.get("id", "")

        # 서체(Font) — id="83" 또는 하위 <font> 태그 존재 여부로 판별
        if pid == "83" or (pname in FONT_SECTION_NAMES and param.find("font") is not None):
            font_tag = param.find("font")
            if font_tag is not None and (font_tag.text or "").strip():
                font_name = font_tag.text.strip()
            continue

        # 크기(Size) — id="3"
        if pid == "3" or pname in SIZE_NAMES:
            if "value" in param.attrib:
                font_size = max(1.0, _safe_float(param.attrib.get("value"), font_size))
            continue

        # 간격(Spacing) -> 자간(Tracking) — id="81" / id="79"
        if pid == "81" or pname in SPACING_NAMES:
            for sub in param.iter("parameter"):
                if sub.attrib.get("id") == "79" or sub.attrib.get("name", "") in TRACKING_NAMES:
                    if "value" in sub.attrib:
                        tracking = _safe_float(sub.attrib.get("value"), tracking)
            continue

        # 면(Face) 색상 및 불투명도 — id="14"
        if pid == "14" or (pname in FONT_SECTION_NAMES and param.find("font") is None):
            face_color = _extract_color_rgba(param, face_color)
            continue

        # 드롭 그림자(Drop Shadow) — id="21"
        if pid == "21" or pname in SHADOW_NAMES:
            shadow_color = _extract_color_rgba(param, shadow_color)
            for sub in param.iter("parameter"):
                sname = sub.attrib.get("name", "")
                if sname in DISTANCE_NAMES and "value" in sub.attrib:
                    shadow_distance = _safe_float(sub.attrib.get("value"), shadow_distance)
                elif sname in ANGLE_NAMES and "value" in sub.attrib:
                    shadow_angle = _safe_float(sub.attrib.get("value"), shadow_angle)
            shadow_enabled = _is_section_enabled(param) or shadow_distance > 0
            continue

        # 윤곽선(Outline) — id="30"
        if pid == "30" or pname in OUTLINE_NAMES:
            outline_color = _extract_color_rgba(param, outline_color)
            for sub in param.iter("parameter"):
                sname = sub.attrib.get("name", "")
                if sname in WIDTH_NAMES and "value" in sub.attrib:
                    outline_width = _safe_float(sub.attrib.get("value"), outline_width)
            outline_enabled = _is_section_enabled(param) or outline_width > 0
            continue

    return MotiStyle(
        font_name=font_name,
        font_size=font_size,
        tracking=tracking,
        face_color=face_color,
        outline_enabled=outline_enabled,
        outline_width=outline_width,
        outline_color=outline_color,
        shadow_enabled=shadow_enabled,
        shadow_distance=shadow_distance,
        shadow_angle=shadow_angle,
        shadow_color=shadow_color,
    )
