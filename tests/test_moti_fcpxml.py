"""Final Cut Pro `.moti` 스캔/파싱 및 `.fcpxml` 프레임 정렬 단위 테스트."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from fcp_subtitler.core.fcpxml_builder import (
    DEFAULT_BASIC_TITLE_UID,
    build_fcpxml,
    ms_to_fcpxml_time,
    write_fcpxml,
)
from fcp_subtitler.core.models import SubtitleSegment
from fcp_subtitler.core.moti_parser import parse_moti_style, scan_motion_templates

KOREAN_MOTI_XML = """<?xml version="1.0" encoding="UTF-8"?>
<ozml version="5.13">
  <scene>
    <style name="스타일" id="100" factoryID="2">
      <parameter name="서체" id="83">
        <font>S-CoreDream-4Regular</font>
      </parameter>
      <parameter name="크기" id="3" value="42.5"/>
      <parameter name="간격" id="81">
        <parameter name="자간" id="79" value="-0.08"/>
      </parameter>
      <parameter name="서체" id="14">
        <parameter name="색상" id="1">
          <parameter name="빨간색" id="1" value="1.0"/>
          <parameter name="초록색" id="2" value="0.9"/>
          <parameter name="파란색" id="3" value="0.2"/>
        </parameter>
        <parameter name="불투명도" id="2" value="0.95"/>
      </parameter>
      <parameter name="윤곽" id="30">
        <parameter name="너비" id="2" value="3.0"/>
        <parameter name="색상" id="1">
          <parameter name="빨간색" id="1" value="0.0"/>
          <parameter name="초록색" id="2" value="0.0"/>
          <parameter name="파란색" id="3" value="0.0"/>
        </parameter>
      </parameter>
      <parameter name="드롭 그림자" id="21">
        <parameter name="거리" id="2" value="5.0"/>
        <parameter name="각도" id="3" value="315.0"/>
        <parameter name="불투명도" id="4" value="0.7"/>
      </parameter>
    </style>
  </scene>
</ozml>
"""

ENGLISH_MOTI_XML = """<?xml version="1.0" encoding="UTF-8"?>
<ozml version="5.13">
  <scene>
    <style name="Style" id="200" factoryID="2">
      <parameter name="Font" id="83">
        <font>HelveticaNeue-Bold</font>
      </parameter>
      <parameter name="Size" id="3" value="56"/>
      <parameter name="Spacing" id="81">
        <parameter name="Tracking" id="79" value="1.2"/>
      </parameter>
      <parameter name="Face" id="14">
        <parameter name="Color" id="1">
          <parameter name="Red" id="1" value="0.1"/>
          <parameter name="Green" id="2" value="0.2"/>
          <parameter name="Blue" id="3" value="0.3"/>
        </parameter>
        <parameter name="Opacity" id="2" value="0.8"/>
      </parameter>
    </style>
  </scene>
</ozml>
"""


def test_scan_motion_templates(tmp_path: Path) -> None:
    tpl_dir = tmp_path / "Titles.localized" / "My Category.localized" / "SubTitle.localized"
    tpl_dir.mkdir(parents=True)
    moti_file = tpl_dir / "SubTitle.moti"
    moti_file.write_text(KOREAN_MOTI_XML, encoding="utf-8")
    # macOS 리소스 포크 파일은 제외되어야 함
    (tpl_dir / "._SubTitle.moti").write_text("", encoding="utf-8")

    found = scan_motion_templates(tmp_path / "Titles.localized")
    assert len(found) == 1
    assert found[0].category == "My Category"
    assert found[0].name == "SubTitle"
    assert found[0].fcp_uid == "~/Titles.localized/My Category.localized/SubTitle.localized/SubTitle.moti"


def test_parse_moti_style_korean_and_english_keys(tmp_path: Path) -> None:
    ko_path = tmp_path / "ko.moti"
    ko_path.write_text(KOREAN_MOTI_XML, encoding="utf-8")
    ko = parse_moti_style(ko_path)
    assert ko.font_name == "S-CoreDream-4Regular"
    assert ko.font_size == pytest.approx(42.5)
    assert ko.tracking == pytest.approx(-0.08)
    assert ko.face_color == pytest.approx((1.0, 0.9, 0.2, 0.95))
    assert ko.outline_enabled is True
    assert ko.outline_width == pytest.approx(3.0)
    assert ko.shadow_enabled is True
    assert ko.shadow_distance == pytest.approx(5.0)
    assert ko.shadow_angle == pytest.approx(315.0)

    en_path = tmp_path / "en.moti"
    en_path.write_text(ENGLISH_MOTI_XML, encoding="utf-8")
    en = parse_moti_style(en_path)
    assert en.font_name == "HelveticaNeue-Bold"
    assert en.font_size == pytest.approx(56.0)
    assert en.tracking == pytest.approx(1.2)
    assert en.face_color == pytest.approx((0.1, 0.2, 0.3, 0.8))


@pytest.mark.parametrize(
    ("ms", "fps", "expected"),
    [
        (0, "30", "0s"),
        (1000, "30", "3000/3000s"),
        (1000, "60", "6000/6000s"),
        (1001, "23.98", "24024/24000s"),
        (1001, "29.97", "30030/30000s"),
    ],
)
def test_ms_to_fcpxml_time_frame_alignment(ms: int, fps: str, expected: str) -> None:
    assert ms_to_fcpxml_time(ms, fps) == expected


def test_build_and_write_fcpxml_valid_xml(tmp_path: Path) -> None:
    ko_path = tmp_path / "Titles.localized" / "Cat" / "MySub" / "MySub.moti"
    ko_path.parent.mkdir(parents=True)
    ko_path.write_text(KOREAN_MOTI_XML, encoding="utf-8")
    tpl = scan_motion_templates(tmp_path / "Titles.localized")[0]
    style = parse_moti_style(ko_path)

    segments = [
        SubtitleSegment(id=1, start_ms=500, end_ms=2500, text="첫 번째 자막"),
        SubtitleSegment(id=2, start_ms=2600, end_ms=4600, text="두 번째 자막\n둘째 줄"),
    ]
    out_file = write_fcpxml(
        segments=segments,
        output_path=tmp_path / "out.fcpxml",
        project_name="테스트프로젝트",
        fps="29.97",
        template=tpl,
        style=style,
    )
    content = out_file.read_text(encoding="utf-8")
    assert content.startswith('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>')

    root = ET.fromstring(content.replace("<!DOCTYPE fcpxml>\n", ""))
    assert root.tag == "fcpxml"
    assert root.attrib["version"] == "1.11"

    effect = root.find("./resources/effect")
    assert effect is not None
    assert effect.attrib["uid"] == tpl.fcp_uid

    titles = root.findall(".//gap/title")
    assert len(titles) == 2
    assert titles[0].attrib["lane"] == "1"
    # 커스텀 .moti 템플릿은 원본 폰트·크기·포맷을 유지하기 위해 <text-style-def>를 덮어쓰지 않음
    assert titles[1].find("./text").text == "두 번째 자막\n둘째 줄"
    assert titles[0].find("./text-style-def") is None

    # 명시적 override_template_style=True일 때만 파싱된 스타일을 <text-style-def>로 출력
    override_xml = build_fcpxml(
        segments,
        project_name="override",
        fps="29.97",
        template=tpl,
        style=style,
        override_template_style=True,
    )
    override_root = ET.fromstring(override_xml.replace("<!DOCTYPE fcpxml>\n", ""))
    override_titles = override_root.findall(".//gap/title")
    assert override_titles[1].find("./text/text-style").text == "두 번째 자막\n둘째 줄"
    style_el = override_titles[0].find("./text-style-def/text-style")
    assert style_el is not None
    assert style_el.attrib["font"] == "S-CoreDream-4Regular"
    assert style_el.attrib["strokeWidth"] == "3.00"
    assert "shadowOffset" in style_el.attrib

    # 템플릿 미지정 시 Basic Title 폴백 및 기본 <text-style-def> 출력 검증
    fallback_xml = build_fcpxml(segments, project_name="fallback", fps="30")
    assert DEFAULT_BASIC_TITLE_UID in fallback_xml
    fallback_root = ET.fromstring(fallback_xml.replace("<!DOCTYPE fcpxml>\n", ""))
    assert fallback_root.find(".//gap/title/text-style-def/text-style") is not None


@pytest.mark.parametrize(
    ("fps", "expected_frame_duration"),
    [
        ("23.98", "1001/24000s"),
        ("29.97", "1001/30000s"),
        ("30", "100/3000s"),
        ("60", "100/6000s"),
    ],
)
def test_build_fcpxml_fps_format_durations(fps: str, expected_frame_duration: str) -> None:
    segments = [SubtitleSegment(id=1, start_ms=0, end_ms=2000, text="프레임 검증")]
    xml_text = build_fcpxml(segments, project_name=f"fps_{fps}", fps=fps)
    root = ET.fromstring(xml_text.replace("<!DOCTYPE fcpxml>\n", ""))
    fmt = root.find("./resources/format")
    assert fmt is not None
    assert fmt.attrib["frameDuration"] == expected_frame_duration
