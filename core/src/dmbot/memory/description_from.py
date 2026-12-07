"""Where an entry's description words came from (#5333): the mark each writer of
`memory_entities.description` stores with the words, and how two marks join. Pure.

The graph-improvement poster (#3742) may quote a description only when it knows whose words they
are, so a writer that sets a description must say where they came from (`Changes` refuses one
that does not). None is unknown: a description from before the mark, or DMbot's own fixed words
("Used in a recap"). Unknown is held: never quoted."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from dmbot.memory.models import UPLOAD_KINDS, UPLOAD_UNKNOWN

DM, UPLOAD, PICTURE, SESSION = "dm", "upload", "picture", "session"
# Safest first (Supervisor's ruling on #5333): the DM's own words; then an upload, which is the
# DM's lore; then a picture, whose yes can be a player's; then the table's spoken lines, which need
# each speaker's consent. Unknown (None) is below them all.
ORDER = (DM, UPLOAD, PICTURE, SESSION)
COLUMNS = ("description_from", "description_upload_kind", "description_speakers")


@dataclass(frozen=True, slots=True)
class From:
    """One mark: `source` is one of `ORDER`; `upload_kind` only with an upload (`UPLOAD_KINDS`);
    `speakers` only with a session (the Discord ids of who said the lines)."""

    source: str
    upload_kind: str | None = None
    speakers: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        if self.source not in ORDER:
            raise ValueError(f"unknown description source {self.source!r}")
        if (self.upload_kind is not None) != (self.source == UPLOAD):
            raise ValueError("an upload kind goes with an upload, and only with one")
        if self.upload_kind is not None and self.upload_kind not in UPLOAD_KINDS:
            raise ValueError(f"unknown upload kind {self.upload_kind!r}")
        if self.speakers and self.source != SESSION:
            raise ValueError("speakers go with a session only")


BY_DM = From(DM)
PICTURED = From(PICTURE)


def uploaded(kind: str) -> From:
    return From(UPLOAD, kind)


def heard(speakers: Iterable[int]) -> From:
    return From(SESSION, speakers=tuple(sorted({int(s) for s in speakers})))


def heard_or_unknown(speakers: Iterable[int]) -> From | None:
    """Words read from these speakers' lines; unknown when none is known, since a session mark with
    no speakers would read as "nobody to check" (the reviewer, #5333)."""
    said = tuple(speakers)
    return heard(said) if said else None


def columns(mark: From | None) -> dict[str, Any]:
    """The three columns for a write that sets a description, from its mark (None: unknown)."""
    if mark is None:
        return dict.fromkeys(COLUMNS)
    return {
        "description_from": mark.source,
        "description_upload_kind": mark.upload_kind,
        "description_speakers": list(mark.speakers) if mark.source == SESSION else None,
    }


def of_row(row: Mapping[str, Any]) -> From | None:
    """The mark a row holds (None: unknown, or a row read without the columns)."""
    source = row.get("description_from")
    if source not in ORDER:
        return None
    if source == SESSION:  # (no speakers recorded: nobody to check is not "nobody spoke")
        return heard_or_unknown(int(s) for s in row.get("description_speakers") or ())
    if source == UPLOAD:  # (a kind not recorded is not known to be the DM's own writing)
        kind = row.get("description_upload_kind")
        return uploaded(kind if kind in UPLOAD_KINDS else UPLOAD_UNKNOWN)
    return From(str(source))


def least(a: From | None, b: From | None) -> From | None:
    """The mark of words joined from two descriptions: the less safe of the two (unknown if either
    is). Two sessions keep everyone who spoke; two uploads of different kinds are of unknown kind,
    as `graph_review.merge_kind` does for a lore quote."""
    if a is None or b is None:
        return None
    if a.source != b.source:
        return a if ORDER.index(a.source) > ORDER.index(b.source) else b
    if a.source == SESSION:
        return heard((*a.speakers, *b.speakers))
    if a.source == UPLOAD and a.upload_kind != b.upload_kind:
        return uploaded(UPLOAD_UNKNOWN)
    return a
