"""Instrument insertion into a score with existing notation."""

from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile

from cli_anything.musescore.core.instruments import add_instrument
from cli_anything.musescore.utils.mscx_xml import read_score_tree


def test_adding_to_a_piano_keeps_both_original_staves(tmp_path):
    source = Path(__file__).parent / "fixtures/twinkle-twinkle/twinkle_twinkle_G.mscz"
    output = tmp_path / "duet.mscz"
    original = read_score_tree(str(source)).find("Score")
    add_instrument(str(source), str(output), "strings.violin", "Violin")
    score = read_score_tree(str(output)).find("Score")

    staves = score.findall("Staff")
    part = score.findall("Part")[-1]
    assert [s.get("id") for s in staves] == ["1", "2", "3"]
    assert part.find("Staff").get("id") == "3"
    assert list(score).index(part) < list(score).index(staves[0])
    assert [ET.tostring(s) for s in staves[:2]] == [ET.tostring(s) for s in original.findall("Staff")]
    assert len(staves[-1].findall("Measure/voice/Rest[durationType='measure']")) == 12


def test_new_staff_aligns_pickup_and_meter_changes_without_copying_notes(tmp_path):
    source, output = tmp_path / "sparse.mscz", tmp_path / "edited.mscz"
    xml = b"""<museScore><Score><Part id="10"><Staff id="7"/></Part><Staff id="7">
        <Measure len="1/4"><voice><TimeSig><sigN>3</sigN><sigD>4</sigD></TimeSig><Chord/></voice></Measure>
        <Measure><voice><Chord/></voice></Measure>
        <Measure><multiMeasureRest>2</multiMeasureRest></Measure>
        <Measure><voice><TimeSig><sigN>5</sigN><sigD>8</sigD></TimeSig><Chord/></voice></Measure>
        </Staff></Score></museScore>"""
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("sparse.mscx", xml)
    add_instrument(str(source), str(output), "strings.violin", "Violin")
    score = read_score_tree(str(output)).find("Score")
    assert score.findall("Part")[-1].get("id") == "11"
    staff = score.find("Staff[@id='8']")
    assert [measure.get("len") for measure in staff.findall("Measure")] == ["1/4", None, None]
    assert [r.findtext("durationType") for r in staff.findall("Measure/voice/Rest")] == ["measure"] * 3
    assert [r.findtext("duration") for r in staff.findall("Measure/voice/Rest")] == ["1/4", "3/4", "5/8"]
    assert not staff.findall(".//Chord")
