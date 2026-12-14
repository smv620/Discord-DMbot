"""The website's Maps page (#4347): a campaign's maps, cut by the player rule in the database door
(`dmbot_web_maps`, migration 0487), and the presses queued through the one queue door as the World
notes and connection edits are (`maps-use`, `maps-show`, `maps-remove`, `maps-takeback`,
`maps-undo`). The bot applies each through the map store in one write, so each is one Undo, and
rechecks who may do it. Words, ids and the picture's open link only: no file key, no story text."""

from __future__ import annotations

import re
from typing import Any

from dmbot.db import Database
from dmbot.web import relationships
from dmbot.web.names import _parse
from dmbot.web.recaps import RecapError, _guild_of, _scoped
from dmbot.web.sessions import Session

MAP_ID = re.compile(r"^[0-9a-f]{32}$")
_BATCH = re.compile(r"^[0-9]{1,15}$")


async def read(db: Database, session: Session, ref: str) -> dict[str, Any]:
    """`{canManage, maps: [...]}`. A map is `{id, title, addedBy, via, mine, openUrl}` and, only for
    a DM and for a person's own maps, `shown` and `state` ("usable", "waiting" or "declined"). The
    door decides who sees which map; this only shapes its rows. Anyone who is not in the
    campaign's server gets `not_allowed`."""
    guild_id, campaign_id = _parse(ref)
    _guild_of(session, guild_id)
    async with db.user(session.user_id, session=session.id_hash) as conn:
        await _scoped(conn, guild_id)
        cur = await conn.execute("SELECT dmbot_web_maps(%s, %s) AS r", (guild_id, campaign_id))
        found = await cur.fetchone()
    got = found["r"] if found else None
    if got is None:
        raise RecapError("not_allowed")
    maps = []
    for m in got["maps"]:
        row: dict[str, Any] = {
            "id": str(m["id"]),
            "title": str(m["title"]),
            "addedBy": str(m["poster"]),
            "via": "discord" if m["via"] == "discord" else "website",
            "mine": bool(m["mine"]),
            "openUrl": f"/pictures/{m['code']}",  # (the site's own open link, as the gallery's)
        }
        if "state" in m:  # (the door sends these only to a DM and for the person's own maps)
            row["shown"] = bool(m["shown"])
            row["state"] = str(m["state"])
        maps.append(row)
    return {"canManage": bool(got["isDm"]), "maps": maps}


async def read_features(db: Database, session: Session, ref: str, map_id: str) -> dict[str, Any]:
    """A map's pins, scale, grid and north for the DM only (#4672, MapBot slice 4a; migration
    0531): `{audience, scale, grid, north, features}` as the door gives them, with each feature's
    points as fractions of the picture (0 to 1, across then down) and its target named in words
    (`target`, null for a label DMbot read but could not match to a kept name). `not_allowed` for
    anyone who is not a DM of the campaign, `not_found` for a map that is not in it. Nothing here
    is shown to the table, whatever the map's audience (4b's answers are, behind
    `DMBOT_MAP_MEASURE`)."""
    guild_id, campaign_id = _parse(ref)
    _guild_of(session, guild_id)
    map_id = _map_id(map_id)
    async with db.user(session.user_id, session=session.id_hash) as conn:
        await _scoped(conn, guild_id)
        cur = await conn.execute(
            "SELECT dmbot_web_map_features(%s, %s, %s) AS r", (guild_id, campaign_id, map_id)
        )
        found = await cur.fetchone()
    got = found["r"] if found else None
    if got is None:
        raise RecapError("not_allowed")
    if got.get("status") != "ok":
        raise RecapError("not_found")
    out: dict[str, Any] = {k: got[k] for k in ("audience", "scale", "grid", "north", "features")}
    out["roads"] = await _roads(db, session, guild_id, campaign_id, map_id, got["scale"])
    out["places"], out["placesMore"] = await _places(db, session, guild_id, campaign_id, map_id)
    return out


async def _places(
    db: Database, session: Session, guild_id: int, campaign_id: str, map_id: str
) -> tuple[list[dict[str, Any]], bool]:
    """The area places the DM may outline on this map (#5535, migration 0690): each `{id, name,
    outlined, pinned, current}` and, for an outlined one, `points` (fractions across then down).
    Outlined first, then pinned on this map, then by name; at most 200, and `more` is true when the
    list was cut so the page can say so. A place that stopped being an area stays listed while it
    has an outline, `current` false, so the DM can take it off."""
    async with db.user(session.user_id, session=session.id_hash) as conn:
        await _scoped(conn, guild_id)
        cur = await conn.execute(
            "SELECT dmbot_web_map_places(%s, %s, %s) AS r", (guild_id, campaign_id, map_id)
        )
        found = await cur.fetchone()
    got = found["r"] if found else None
    if got is None or got.get("status") != "ok":
        return [], False
    places: list[dict[str, Any]] = []
    for r in got["places"]:
        row: dict[str, Any] = {
            "id": str(r["id"]),
            "name": str(r["name"]),
            "outlined": bool(r["outlined"]),
            "pinned": bool(r["pinned"]),
            "current": bool(r["current"]),
        }
        if row["outlined"]:
            row["points"] = [float(v) for v in r["points"]]
        places.append(row)
    return places, bool(got["more"])


async def _roads(
    db: Database,
    session: Session,
    guild_id: int,
    campaign_id: str,
    map_id: str,
    scale: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """The roads the DM may trace on this map (#5530, migration 0689): each `{id, label, traced,
    current}` and, for a traced road, `lengthWords` ("about 42 miles", worked out here from the
    DM's line, the picture's size and the map's scale; none with no scale: DMbot never guesses) and
    `points` (fractions across then down). A road that has ended stays listed while it has a trace,
    `current` false, so the DM can take it off."""
    from dmbot.maps import measure

    async with db.user(session.user_id, session=session.id_hash) as conn:
        await _scoped(conn, guild_id)
        cur = await conn.execute(
            "SELECT dmbot_web_map_roads(%s, %s, %s) AS r", (guild_id, campaign_id, map_id)
        )
        found = await cur.fetchone()
    got = found["r"] if found else None
    if got is None or got.get("status") != "ok":
        return []
    width, height = got.get("width"), got.get("height")
    roads: list[dict[str, Any]] = []
    for r in got["roads"]:
        row: dict[str, Any] = {
            "id": str(r["id"]),
            "label": str(r["label"]),
            "traced": bool(r["traced"]),
            "current": bool(r["current"]),
        }
        if row["traced"]:
            row["points"] = [float(v) for v in r["points"]]
            said = None
            if scale and width and height:
                info = measure.MapInfo(
                    "", "", "other", int(width), int(height), float(scale["value"]),
                    str(scale["unit"]), 0.0, False,
                )  # fmt: skip
                length = measure.trace_length(info, row["points"])
                said = measure.rounded(length, info.unit) if length is not None else None
            if said:
                row["lengthWords"] = f"about {said}"
        roads.append(row)
    return roads


# A traced road: 2 to 60 points (`store.TRACE_MAX_POINTS`, the same number as the queue door's text
# shape in migration 0689).
TRACE_MAX = 60


def _map_id(value: object) -> str:
    if not isinstance(value, str) or not MAP_ID.fullmatch(value):
        raise RecapError("not_found")
    return value


async def _queue(db: Database, session: Session, ref: str, action: str, text: str) -> str:
    return await relationships._queue(
        db, session, ref, entity=None, action=action, target="", text=text, flag=False
    )


async def queue_use(db: Database, session: Session, ref: str, map_id: str, body: object) -> str:
    """A DM's yes or no to "A map from <player>: use it?" (only a DM; the bot checks)."""
    yes = body.get("yes") if isinstance(body, dict) else None
    if not isinstance(yes, bool):
        raise RecapError("bad_action")
    return await _queue(db, session, ref, "maps-use", f"{_map_id(map_id)} {'yes' if yes else 'no'}")


async def queue_show(db: Database, session: Session, ref: str, map_id: str, body: object) -> str:
    """Show to the table, or back to the DMs only (only a DM; the bot checks)."""
    shown = body.get("shown") if isinstance(body, dict) else None
    if not isinstance(shown, bool):
        raise RecapError("bad_action")
    word = "shown" if shown else "hidden"
    return await _queue(db, session, ref, "maps-show", f"{_map_id(map_id)} {word}")


async def queue_remove(db: Database, session: Session, ref: str, map_id: str) -> str:
    """A DM removes a map; the picture stays (only a DM; the bot checks)."""
    return await _queue(db, session, ref, "maps-remove", _map_id(map_id))


async def queue_takeback(db: Database, session: Session, ref: str, map_id: str) -> str:
    """A poster takes their own map back; the picture stays (the bot checks it is theirs)."""
    return await _queue(db, session, ref, "maps-takeback", _map_id(map_id))


async def queue_undo(db: Database, session: Session, ref: str, batch: str) -> str:
    """↩ Undo of a Maps press by the change number its answer carried. The bot reads the number
    again in the sender's own done Maps presses before it undoes anything."""
    if not _BATCH.fullmatch(batch):
        raise RecapError("not_found")
    return await _queue(db, session, ref, "maps-undo", batch)


# A fraction of the picture, 0 to 1 with at most 4 decimals; a distance of up to 6 digits and 2
# decimals. The same shapes the queue door checks (0688).
_FRACTION = re.compile(r"(0|1|0\.[0-9]{1,4}|1\.0{1,4})")
_DISTANCE = re.compile(r"[0-9]{1,6}(\.[0-9]{1,2})?")


def _fraction(value: object) -> str:
    """A number from 0 to 1 as the door's text (at most 4 decimals); anything else is refused."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0.0 <= value <= 1.0:
        raise RecapError("bad_action")
    text = f"{round(float(value), 4):.4f}".rstrip("0").rstrip(".") or "0"
    if not _FRACTION.fullmatch(text):
        raise RecapError("bad_action")
    return text


async def queue_scale(db: Database, session: Session, ref: str, map_id: str, body: object) -> str:
    """The DM's scale from two clicked points and the distance between them (#5523): `{ends: [x1,
    y1, x2, y2], distance, unit}`, the points as fractions of the picture (only a DM; the bot
    checks and works out the pixel scale from the picture's own size)."""
    if not isinstance(body, dict):
        raise RecapError("bad_action")
    ends, distance, unit = body.get("ends"), body.get("distance"), body.get("unit")
    if not isinstance(ends, list) or len(ends) != 4 or unit not in ("feet", "miles"):
        raise RecapError("bad_action")
    # Range first: float() of a huge JSON integer would overflow into a 500.
    if (
        isinstance(distance, bool)
        or not isinstance(distance, (int, float))
        or not 0 < distance < 1e6
    ):
        raise RecapError("bad_action")
    typed = f"{round(float(distance), 2):.2f}".rstrip("0").rstrip(".")
    if not _DISTANCE.fullmatch(typed) or float(typed) <= 0:
        raise RecapError("bad_action")
    points = " ".join(_fraction(e) for e in ends)
    return await _queue(
        db, session, ref, "maps-scale", f"{_map_id(map_id)} {points} {typed} {unit}"
    )


async def queue_pin(db: Database, session: Session, ref: str, map_id: str, body: object) -> str:
    """The DM drags one pin to a new place (#5523): `{pin, at: [x, y]}`, the point as fractions of
    the picture (only a DM; the bot checks the pin is on this map)."""
    if not isinstance(body, dict):
        raise RecapError("bad_action")
    pin, at = body.get("pin"), body.get("at")
    if not isinstance(pin, str) or not MAP_ID.fullmatch(pin):
        raise RecapError("bad_action")
    if not isinstance(at, list) or len(at) != 2:
        raise RecapError("bad_action")
    return await _queue(
        db,
        session,
        ref,
        "maps-pin",
        f"{_map_id(map_id)} {pin} {_fraction(at[0])} {_fraction(at[1])}",
    )


async def queue_trace(db: Database, session: Session, ref: str, map_id: str, body: object) -> str:
    """The DM traces a road (#5530): `{road, points: [[x, y], ...]}`, 2 to 60 points as fractions of
    the picture (only a DM; the bot checks the road is a kept one with a place pinned on this
    map)."""
    if not isinstance(body, dict):
        raise RecapError("bad_action")
    road, points = body.get("road"), body.get("points")
    if not isinstance(road, str) or not MAP_ID.fullmatch(road):
        raise RecapError("bad_action")
    if not isinstance(points, list) or not 2 <= len(points) <= TRACE_MAX:
        raise RecapError("bad_action")
    flat: list[str] = []
    for point in points:
        if not isinstance(point, list) or len(point) != 2:
            raise RecapError("bad_action")
        flat += [_fraction(point[0]), _fraction(point[1])]
    return await _queue(
        db, session, ref, "maps-trace", f"{_map_id(map_id)} {road} {' '.join(flat)}"
    )


async def queue_trace_clear(
    db: Database, session: Session, ref: str, map_id: str, body: object
) -> str:
    """The DM takes its trace of a road off the map (#5530; only a DM; the bot checks)."""
    road = body.get("road") if isinstance(body, dict) else None
    if not isinstance(road, str) or not MAP_ID.fullmatch(road):
        raise RecapError("bad_action")
    return await _queue(db, session, ref, "maps-trace-clear", f"{_map_id(map_id)} {road}")


# An outline: 3 to 60 points (`store.AREA_MAX_POINTS`, the same number as the queue door's text
# shape in migration 0690).
AREA_MAX = 60


async def queue_area(db: Database, session: Session, ref: str, map_id: str, body: object) -> str:
    """The DM draws a place's outline (#5535): `{place, points: [[x, y], ...]}`, 3 to 60 points as
    fractions of the picture (only a DM; the bot checks the place is a kept area place)."""
    if not isinstance(body, dict):
        raise RecapError("bad_action")
    place, points = body.get("place"), body.get("points")
    if not isinstance(place, str) or not MAP_ID.fullmatch(place):
        raise RecapError("bad_action")
    if not isinstance(points, list) or not 3 <= len(points) <= AREA_MAX:
        raise RecapError("bad_action")
    flat: list[str] = []
    for point in points:
        if not isinstance(point, list) or len(point) != 2:
            raise RecapError("bad_action")
        flat += [_fraction(point[0]), _fraction(point[1])]
    return await _queue(
        db, session, ref, "maps-area", f"{_map_id(map_id)} {place} {' '.join(flat)}"
    )


async def queue_area_clear(
    db: Database, session: Session, ref: str, map_id: str, body: object
) -> str:
    """The DM takes its outline of a place off the map (#5535; only a DM; the bot checks)."""
    place = body.get("place") if isinstance(body, dict) else None
    if not isinstance(place, str) or not MAP_ID.fullmatch(place):
        raise RecapError("bad_action")
    return await _queue(db, session, ref, "maps-area-clear", f"{_map_id(map_id)} {place}")
