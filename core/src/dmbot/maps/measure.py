"""Measuring on a kept map (#4670, MapBot layers slice 4b; docs/design/mapbot_layers.md §4.3, §4.4
and §9; Supervisor's ruling on #4670): a straight line between two pins with the map's scale, and
the bearing from one to the other with its north. Pure: no database, no Discord, no AI.

Rules kept here:
- **No scale, no distance** (§4.3): a map with no scale gives no number, never a guess.
- **Which map** (§4.4): the most detailed map with both places (a battle or building map before a
  settlement's, before a region's, before the world's) and, for a distance, a scale; the next one up
  when the most detailed has none. Maps are never averaged.
- **Measured is never exact** (§9): numbers are rounded and always said "about".
- **North** is the map's own (read from a compass or set by the DM), else assumed up, and an answer
  resting on that says so.
- **Inside an outline** (#5536): the DM's own area outlines only, by the even-odd rule; the smallest
  that holds a pin answers, and a tie (or a crossing outline beside another) answers nothing.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from dmbot.maps import measure_words as words

# How detailed a map is, by its kind: the smaller the number, the closer in (§4.4).
DETAIL = {"battle": 0, "building": 1, "settlement": 2, "region": 3, "world": 4, "other": 5}


@dataclass(frozen=True, slots=True)
class MapInfo:
    id: str
    title: str
    kind: str
    width: int | None
    height: int | None
    per_px: float | None  # distance per pixel of the full-size picture, or None: no scale
    unit: str  # "miles" or "feet" ("" with no scale)
    north: float  # degrees clockwise from the top of the picture
    north_known: bool  # read from a compass or set by the DM (not assumed up)
    created_at: int = 0  # the newer of two maps of one kind answers first


@dataclass(frozen=True, slots=True)
class Pin:
    map_id: str
    place_id: str
    x: float  # across, 0 to 1
    y: float  # down, 0 to 1


@dataclass(frozen=True, slots=True)
class Trace:
    """A road the DM traced on a map (#5530): the line, as fractions (across, down, in pairs), and
    the two places the road joins."""

    map_id: str
    road_id: str
    a: str
    b: str
    points: tuple[float, ...]


def trace_length(m: MapInfo, points: Sequence[float]) -> float | None:
    """The whole traced line in the map's unit: the sum of its segments in the picture's pixels
    times the scale; None with no scale or no size, as `distance`. The line is the DM's own, so it
    is measured as drawn, never clipped to the road's two pins."""
    if m.per_px is None or not m.width or not m.height or len(points) < 4:
        return None
    xs, ys = points[0::2], points[1::2]
    pixels = sum(
        math.hypot((x2 - x1) * m.width, (y2 - y1) * m.height)
        for x1, y1, x2, y2 in zip(xs, ys, xs[1:], ys[1:], strict=False)
    )
    return pixels * m.per_px


def along_a_road(
    maps: Sequence[MapInfo], traces: Sequence[Trace], a: str, b: str
) -> tuple[MapInfo, float] | None:
    """The map to answer from and the length along the DM's traced road between a and b (§9, third
    in the order): among the maps with a scale and a trace of a road joining them, the most
    detailed one (`DETAIL`, as `choose`), newest first. None when there is none."""
    by_id = {m.id: m for m in maps if m.per_px and m.width and m.height}
    found = [(by_id[t.map_id], t) for t in traces if t.map_id in by_id and {t.a, t.b} == {a, b}]
    found.sort(key=lambda mt: (DETAIL.get(mt[0].kind, 5), -mt[0].created_at, mt[0].id))
    for m, t in found:
        length = trace_length(m, t.points)
        if length is not None:
            return m, length
    return None


def distance(m: MapInfo, a: Pin, b: Pin) -> float | None:
    """The straight line from a to b in the map's unit, or None with no scale or no size."""
    if m.per_px is None or not m.width or not m.height:
        return None
    return math.hypot((b.x - a.x) * m.width, (b.y - a.y) * m.height) * m.per_px


def bearing(m: MapInfo, a: Pin, b: Pin) -> float | None:
    """Degrees clockwise from north, from a towards b; None when they sit on one spot. The
    picture's pixels are used (a map need not be square) when its size is known."""
    w, h = (m.width or 1), (m.height or 1)
    dx, dy = (b.x - a.x) * w, (b.y - a.y) * h
    if dx == 0 and dy == 0:
        return None
    on_picture = math.degrees(math.atan2(dx, -dy))  # (0 = up, 90 = right)
    return (on_picture - m.north) % 360.0


def direction(degrees: float) -> str:
    """One of the eight directions (§9)."""
    return words.DIRECTIONS[round(degrees / 45.0) % 8]


def rounded(value: float, unit: str) -> str | None:
    """A measured number as said: miles whole from 10 up, to a half below; feet to the nearest 5;
    with its unit, singular for one. None when it is less than the smallest it says (never
    "about 0 miles": the answer says "less than a mile" instead)."""
    # (halves round up: Python's round() takes them to the even number, which could say "0")
    if unit == "feet":
        if value < 2.5:
            return None
        return f"{max(5, math.floor(value / 5.0 + 0.5) * 5)} feet"
    if value < 0.75:
        return None
    if value < 10:
        said = f"{max(1.0, math.floor(value * 2 + 0.5) / 2):g}"
        return f"{said} mile" if said == "1" else f"{said} miles"
    return f"{math.floor(value + 0.5)} miles"


SMALLEST = {"feet": "5 feet", "miles": "a mile"}


def choose(
    maps: Sequence[MapInfo], pins: Sequence[Pin], a: str, b: str, *, need_scale: bool
) -> tuple[MapInfo | None, MapInfo | None]:
    """(the map to answer from, the most detailed map with both places). The first is None when no
    map has both or, for a distance, none with both has a scale; the second says which map to name
    then ("this map has no scale")."""
    on: dict[str, set[str]] = {}
    for p in pins:
        on.setdefault(p.map_id, set()).add(p.place_id)
    both = sorted(
        (m for m in maps if {a, b} <= on.get(m.id, set())),
        key=lambda m: (DETAIL.get(m.kind, 5), -m.created_at, m.id),
    )
    if not both:
        return None, None
    if need_scale:
        usable = [m for m in both if m.per_px and m.width and m.height]
        return (usable[0] if usable else None), both[0]
    # (a direction is truest on a map whose size is known: a wide map is not square)
    sized = [m for m in both if m.width and m.height]
    return (sized or both)[0], both[0]


def pin_of(pins: Sequence[Pin], map_id: str, place_id: str) -> Pin | None:
    return next((p for p in pins if p.map_id == map_id and p.place_id == place_id), None)


# ---- inside an outline (#5536 6a; the DM's area outlines of 5c, #5535) ----


@dataclass(frozen=True, slots=True)
class Area:
    """A place's outline the DM drew on a map (5c): the points as fractions (across, down, in
    pairs), closed by the last point joining the first. It may cross itself."""

    map_id: str
    place_id: str
    points: tuple[float, ...]


_ON_EDGE = (
    1e-9  # (how near a point to a line counts as on it: a distance, in fractions of the picture)
)


def _off_line(x: float, y: float, x1: float, y1: float, x2: float, y2: float) -> float:
    """How far the point is from the line through the two (a distance, so one tolerance fits every
    edge length); the distance to the first point when the two are the same."""
    length = math.hypot(x2 - x1, y2 - y1)
    if length == 0:
        return math.hypot(x - x1, y - y1)
    return abs((x2 - x1) * (y - y1) - (y2 - y1) * (x - x1)) / length


def _on_segment(x: float, y: float, x1: float, y1: float, x2: float, y2: float) -> bool:
    if _off_line(x, y, x1, y1, x2, y2) > _ON_EDGE:
        return False
    return (
        min(x1, x2) - _ON_EDGE <= x <= max(x1, x2) + _ON_EDGE
        and min(y1, y2) - _ON_EDGE <= y <= max(y1, y2) + _ON_EDGE
    )


def _corners(points: Sequence[float]) -> list[tuple[float, float]]:
    return list(zip(points[0::2], points[1::2], strict=True))


def inside(x: float, y: float, points: Sequence[float]) -> bool:
    """Whether the point (fractions) is inside the outline, by the even-odd rule, so an outline
    that crosses itself still has one answer (#5536, the ruled note). A point on an edge is inside.
    An outline of fewer than three points, or whose points all lie on one line, holds nothing."""
    if len(points) < 6 or len(points) % 2 or _flat(points):
        return False
    corners = _corners(points)
    held = False
    for (x1, y1), (x2, y2) in zip(corners, corners[1:] + corners[:1], strict=True):
        if _on_segment(x, y, x1, y1, x2, y2):
            return True
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
            held = not held
    return held


def _flat(points: Sequence[float]) -> bool:
    """All the points on one line (or one point): an outline with no inside. Never the signed size,
    whose lobes cancel on an outline that crosses itself. The line runs from the first point to the
    first one that differs from it, so a corner drawn twice doesn't flatten a real shape."""
    corners = _corners(points)
    x0, y0 = corners[0]
    other = next(((x, y) for x, y in corners if math.hypot(x - x0, y - y0) > _ON_EDGE), None)
    if other is None:
        return True
    return all(_off_line(x, y, x0, y0, *other) <= _ON_EDGE for x, y in corners)


def crosses(points: Sequence[float]) -> bool:
    """Whether the outline meets itself anywhere but where neighbouring edges join: a crossing, a
    corner on another edge, edges that overlap, or a corner drawn twice. It only makes `holder`
    careful, so any touch counts."""
    if len(points) < 6 or len(points) % 2:
        return False
    corners = _corners(points)
    edges = list(zip(corners, corners[1:] + corners[:1], strict=True))
    n = len(edges)

    def side(a: tuple[float, float], b: tuple[float, float], c: tuple[float, float]) -> float:
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    for i in range(n):
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue  # (neighbours through the closing edge)
            (p1, p2), (q1, q2) = edges[i], edges[j]
            if side(p1, p2, q1) * side(p1, p2, q2) < 0 and side(q1, q2, p1) * side(q1, q2, p2) < 0:
                return True
            if (
                _on_segment(*q1, *p1, *p2) or _on_segment(*q2, *p1, *p2)
                or _on_segment(*p1, *q1, *q2) or _on_segment(*p2, *q1, *q2)
            ):  # fmt: skip
                return True
    return False


def area_size(points: Sequence[float]) -> float:
    """The outline's size in fractions of the picture (the shoelace sum, closed; a crossing
    outline's lobes may cancel). Only for comparing two outlines of one map: the smaller one that
    holds a pin is the nearer answer ("inside Bryn Shander" before "inside Icewind Dale")."""
    if len(points) < 6 or len(points) % 2:
        return 0.0
    xs, ys = list(points[0::2]), list(points[1::2])
    twice = sum(
        x1 * y2 - x2 * y1
        for x1, y1, x2, y2 in zip(xs, ys, xs[1:] + xs[:1], ys[1:] + ys[:1], strict=True)
    )
    return abs(twice) / 2


def holder(pin: Pin, areas: Sequence[Area]) -> Area | None:
    """The smallest of this map's outlines that holds the pin, never the pin's own place's. None
    when none does, when the two smallest are the same size, or when more than one holds it and one
    of those crosses itself (its lobes cancel in the size, so which is smaller isn't known): a tie
    is never settled by a guess."""
    holding = sorted(
        (
            a for a in areas
            if a.map_id == pin.map_id and a.place_id != pin.place_id
            and inside(pin.x, pin.y, a.points)
        ),
        key=lambda a: (area_size(a.points), a.place_id),
    )  # fmt: skip
    if not holding:
        return None
    if len(holding) > 1 and (
        math.isclose(
            area_size(holding[0].points),
            area_size(holding[1].points),
            rel_tol=1e-9,
            abs_tol=1e-12,
        )  # (one size, however the rounding fell)
        or any(crosses(a.points) for a in holding)
    ):
        return None
    return holding[0]


def where(
    maps: Sequence[MapInfo],
    pins: Sequence[Pin],
    areas: Sequence[Area],
    a: tuple[str, str],
    area_names: Mapping[str, str],
) -> str | None:
    """'On the … map, Targos is inside Ten-Towns.' (#5536 6b, the ruled note): from the most
    detailed map with a pin of the place (`DETAIL`, newest first, as `choose`) whose outlines give
    one holder (`holder`; never a guess); the next map down when that one gives none. `a` is (the
    place's id, its name as said); `area_names` the names of the outlines' places the asker may
    know (an outline of any other place is as no outline). None when no map answers."""
    place_id, said = a
    known = [ar for ar in areas if ar.place_id in area_names]
    ordered = sorted(maps, key=lambda m: (DETAIL.get(m.kind, 5), -m.created_at, m.id))
    for m in ordered:
        pin = pin_of(pins, m.id, place_id)
        if pin is None:
            continue
        held = holder(pin, [ar for ar in known if ar.map_id == m.id])
        if held is not None:
            return words.inside(said, area_names[held.place_id], m.title)
    return None


def answer(
    kind: str,
    maps: Sequence[MapInfo],
    pins: Sequence[Pin],
    a: tuple[str, str],
    b: tuple[str, str],
    *,
    dm: bool,
    traces: Sequence[Trace] = (),
) -> str:
    """The answer's words, `kind` "far" or "way", for the places a and b as (id, name), in the
    order the question gave them. Always an answer: a number, a direction, or what is missing, with
    the fix said to the DM (`dm`). `maps` are only those the asker may see: a player's are the
    table's, so a player is never told a hidden map exists."""
    (a_id, a_name), (b_id, b_name) = a, b
    seen = {m.id for m in maps}
    pins = [p for p in pins if p.map_id in seen]
    if kind == "far":
        # (a road the DM traced beats a straight line, §9: said "along the road", never "straight")
        along = along_a_road(maps, [t for t in traces if t.map_id in seen], a[0], b[0])
        if along is not None:
            on, length = along
            amount = rounded(length, on.unit)
            if amount is None:
                return words.at_most_along(SMALLEST[on.unit], a[1], b[1], on.title)
            return words.far_along(amount, a[1], b[1], on.title)
    if not any(p.place_id == a_id for p in pins):
        return words.not_on_a_map(a_name, dm=dm)
    if not any(p.place_id == b_id for p in pins):
        return words.not_on_a_map(b_name, dm=dm)
    used, closest = choose(maps, pins, a_id, b_id, need_scale=kind == "far")
    if closest is None:
        return words.no_shared_map(a_name, b_name, dm=dm)
    if used is None:
        return words.no_scale(closest.title, dm=dm)
    pa, pb = pin_of(pins, used.id, a_id), pin_of(pins, used.id, b_id)
    assert pa is not None and pb is not None
    if kind == "far":
        d = distance(used, pa, pb)
        assert d is not None
        amount = rounded(d, used.unit)
        if amount is None:
            return words.at_most(SMALLEST[used.unit], a_name, b_name, used.title)
        return words.far(amount, a_name, b_name, used.title)
    deg = bearing(used, pb, pa)  # ("which way is A from B": from B towards A)
    if deg is None:
        return words.same_spot(a_name, b_name, used.title)
    return words.way(a_name, direction(deg), b_name, used.title, north_known=used.north_known)
