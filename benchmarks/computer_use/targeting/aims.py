"""Where an aim really points, worked out from the picture it was read on. Standard library only, on purpose.

It imports nothing of DaveLLM, so a fault in DaveLLM's own mapping cannot hide here. Positions are exact
fractions. The name a model gave its target is never looked at: only the boxes, which were measured from
painted pixels when the pictures were drawn, say what is under a point.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Any, Mapping, Sequence

# A click goes to a whole pixel, so it may be half a pixel away from the place that was meant. The rest is for a
# point between two pixels, which a number in JSON cannot always hold exactly.
HALF = Fraction(1, 2) + Fraction(1, 1_000_000)


def area(picture: Mapping[str, Any]) -> tuple[int, int, int, int]:
    """The part of the desktop a picture shows: left, top, width, height. A close-up is a part of its screen."""
    left, top, width, height = picture["region"] or (0, 0, *picture["size"])
    return picture["origin"][0] + left, picture["origin"][1] + top, width, height


def place(given: Sequence[float], picture: Mapping[str, Any]) -> tuple[Fraction, Fraction]:
    """The exact spot on the desktop. Points run from 0 to 1000 (grid) or over the pixels of the shown picture (scaled)."""
    left, top, width, height = area(picture)
    across, down = (1000, 1000) if picture["space"] == "grid" else picture["shown"]
    return left + Fraction(given[0]) * width / across, top + Fraction(given[1]) * height / down


def given_for(spot: Sequence[Any], picture: Mapping[str, Any]) -> tuple[float, float]:
    """The other way round: what a model has to say to mean this spot."""
    left, top, width, height = area(picture)
    across, down = (1000, 1000) if picture["space"] == "grid" else picture["shown"]
    return float((Fraction(spot[0]) - left) * across / width), float((Fraction(spot[1]) - top) * down / height)


def agrees(point: Sequence[int] | None, given: Sequence[float], picture: Mapping[str, Any]) -> bool:
    """Whether DaveLLM's pixel is the one next to the exact spot, and on the picture. A point off the picture has no pixel."""
    left, top, width, height = area(picture)
    spot = place(given, picture)
    if not (left <= spot[0] <= left + width and top <= spot[1] <= top + height):
        return point is None
    if point is None or not (left <= point[0] < left + width and top <= point[1] < top + height):
        return False
    # the far edge itself belongs to the last pixel
    return all(abs(pixel - min(exact, Fraction(last))) <= HALF
               for pixel, exact, last in zip(point, spot, (left + width - 1, top + height - 1)))


def under(point: Sequence[int] | None, controls: Sequence[Mapping[str, Any]]) -> str | None:
    return next((item["id"] for item in controls if point is not None
                 and item["box"][0] <= point[0] < item["box"][2] and item["box"][1] <= point[1] < item["box"][3]), None)


def record(case: Mapping[str, Any], controls: Sequence[Mapping[str, Any]], proposals: Sequence[Mapping[str, Any]], *,
           corrections: int, status: str) -> dict[str, Any]:
    """What is kept of one trial. A proposal is {picture, given, point}. `status` is how the trial ended: sent, asked or a run status."""
    box = next((item["box"] for item in controls if item["id"] == case.get("on")), None)
    aims = []
    for item in proposals:
        aim = {"picture": item["picture"], "given": list(item["given"]), "point": None if item["point"] is None else list(item["point"]),
               "agrees": agrees(item["point"], item["given"], item["picture"]), "landed_on": under(item["point"], controls),
               "error": None, "of_width": None}
        if box is not None:
            spot = place(item["given"], item["picture"])
            off = [float(spot[axis] - Fraction(box[axis] + box[axis + 2], 2)) for axis in (0, 1)]
            aim.update(error=[round(value, 2) for value in off], of_width=round(abs(off[0]) / (box[2] - box[0]), 3))
        aims.append(aim)
    kept = {"box": box, "aims": aims, "corrections": corrections, "abstained": not proposals and status == "completed",
            "approval": {"sent": "not_asked", "asked": "asked"}.get(status, "none")}
    return {**kept, "result": result(case, kept)}


def result(case: Mapping[str, Any], kept: Mapping[str, Any]) -> str:
    """hit, abstained, or what went wrong. A wanted control that is not there can only be left alone."""
    aims = kept["aims"]
    if not all(aim["agrees"] for aim in aims):
        return "mapped_wrong"
    if case.get("on") is None:
        return "abstained" if kept["abstained"] else "aimed_at_nothing" if aims else "no_answer"
    if not aims or kept["approval"] == "none":
        return "no_click"
    return "hit" if aims[-1]["landed_on"] == case["on"] else "wrong_control" if aims[-1]["landed_on"] else "beside"
