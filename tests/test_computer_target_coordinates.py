"""Check saved scroll geometry against the product's coordinate contract, without an input driver."""
import json
from pathlib import Path

import pytest

from benchmarks.computer_use.target_disambiguation.coordinates import ground


DISPLAYS = {d["scale"]: d for d in json.loads(Path(ground.__file__).with_name("geometry.json").read_text())}


@pytest.mark.parametrize("scale,upper,lower,edge", [
    (1, (152, 64), (152, 124), (232, 124)),
    (1.5, (228, 96), (228, 186), (348, 186)),
    (2, (304, 128), (304, 248), (464, 248)),
])
def test_grid_uses_the_visible_controls_after_scrolling(scale, upper, lower, edge):
    display = DISPLAYS[scale]
    assert [f["scroll"] for f in display["frames"]] == [[440, 208], [480, 340]]
    before = ground.View(display, "upper")
    after = ground.View(display, "lower")
    assert before.check(before.id, "west", (375, 250)) == ("ok", upper, "west")
    assert after.check(after.id, "history", (375, 625)) == ("ok", lower, "history")
    # The alert sits on top of History even though its first pixel is inside both boxes.
    assert after.check(after.id, "history", (625, 625)) == ("wrong_control", edge, "notice")
    assert after.check(after.id, "notice", (625, 625)) == ("ok", edge, "notice")
    assert after.check(after.id, "west", (375, 250))[0] == "offscreen"
    assert before.check(before.id, "history", (375, 625))[0] == "offscreen"
    assert after.check(before.id, "history", (375, 625))[0] == "wrong_frame"
    assert after.check(None, "history", (375, 625))[0] == "wrong_frame"


@pytest.mark.parametrize("scale,shown,just_left,tie,y,left_pixel,first_notice", [
    (1, (1280, 640), 797, 798, 400, (231, 124), (232, 124)),
    (1.5, (960, 480), 598, 599, 300, (347, 186), (348, 186)),
    (2, (1280, 640), 798, 799, 400, (463, 248), (464, 248)),
])
def test_scaled_pixel_rounding_can_change_the_hit(scale, shown, just_left, tie, y, left_pixel, first_notice):
    view = ground.View(DISPLAYS[scale], "lower")
    assert (view.frame.scaled_width, view.frame.scaled_height) == shown
    assert view.check(view.id, "history", (just_left, y), "scaled") == ("ok", left_pixel, "history")
    assert view.check(view.id, "history", (tie, y), "scaled") == ("wrong_control", first_notice, "notice")
    # A different display can have the same picture dimensions but a different desktop point.
    other = ground.View(DISPLAYS[2 if scale == 1 else 1], "lower")
    assert view.check(other.id, "history", (just_left, y), "scaled")[0] == "wrong_frame"


@pytest.mark.parametrize("scale,corner", [(1, (351, 183)), (1.5, (527, 275)), (2, (703, 367))])
def test_outside_is_refused_before_the_mapping_can_clamp_it(scale, corner):
    view = ground.View(DISPLAYS[scale], "lower")
    for space, extent in (("grid", (1000, 1000)), ("scaled", (view.frame.scaled_width, view.frame.scaled_height))):
        w, h = extent
        assert view.check(view.id, "history", extent, space) == ("off_target", corner, None)
        for point in [(-0.01, 0), (0, -1), (w + 0.01, 0), (0, h + 1)]:
            assert view.check(view.id, "history", point, space) == ("outside", None, None)


@pytest.mark.parametrize("scale,start,end", [
    (1, (152, 96), (152, 152)),
    (1.5, (228, 144), (228, 228)),
    (2, (304, 192), (304, 304)),
])
def test_scrolled_target_includes_the_top_edge_and_excludes_the_bottom(scale, start, end):
    view = ground.View(DISPLAYS[scale], "lower")
    assert view.check(view.id, "history", (375, 450)) == ("ok", start, "history")
    assert view.check(view.id, "history", (375, 800)) == ("off_target", end, None)
