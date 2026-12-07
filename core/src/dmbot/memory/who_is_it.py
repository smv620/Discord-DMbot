"""The decision rule for "who is he?" (#2790, slice 1): given the AI's scored candidates for a
pronoun or description ("he", "the king", "his sister"), accept the top one, ask the DM, or keep an
unnamed person. Pure: no AI, no database, no network.

The rule is the owner's (2026-10-28) as Supervisor narrowed it after the calibration run
(#2790, 2026-11-29): at 80% or more the answer is accepted; below 40% (or when "someone not listed"
is on top) the relationship is kept with an unnamed person, never dropped; anything in between is
asked, with the top pick first. The signal-to-noise accept for the band in between ("likely") was
dropped: on the calibration set it was right 1 time in 7, and it was where the passages the text
leaves open landed. The DM decides every name DMbot is not sure of. Confidences are percentages
(0 to 100).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

NOT_LISTED = "someone not listed"  # a real candidate: the person may be none of the names offered
ACCEPT_AT = 80.0
UNNAMED_BELOW = 40.0
MAX_CANDIDATES = 5


class Verdict(Enum):
    ACCEPT = "accept"
    ASK = "ask"  # flagged to the DM as a question
    UNNAMED = "unnamed"  # kept as "unnamed - Ken's sister"


@dataclass(frozen=True, slots=True)
class Candidate:
    name: str
    confidence: float  # percent


@dataclass(frozen=True, slots=True)
class Decision:
    verdict: Verdict
    name: str | None  # the accepted name, or the top pick being asked about
    top: float = 0.0  # the top confidence the rule used, after dropping and clamping


def _is_not_listed(name: str) -> bool:
    return name.strip().casefold() == NOT_LISTED


def decide(candidates: list[Candidate]) -> Decision:
    """What to do with the AI's answer. Only the top MAX_CANDIDATES count; a candidate list with
    nothing in it is an unnamed person (the relationship is still a stated fact)."""
    # The AI's numbers are untrusted: one that is not a number is dropped, the rest kept in 0..100.
    # A tie goes to "someone not listed", the safe side: an unnamed person is never a wrong name.
    clean = [
        Candidate(c.name, min(max(c.confidence, 0.0), 100.0))
        for c in candidates
        if math.isfinite(c.confidence)
    ]
    ranked = sorted(clean, key=lambda c: (-c.confidence, not _is_not_listed(c.name)))[
        :MAX_CANDIDATES
    ]
    if not ranked:
        return Decision(Verdict.UNNAMED, None)
    top = ranked[0]
    if _is_not_listed(top.name) or top.confidence < UNNAMED_BELOW:
        return Decision(Verdict.UNNAMED, None, top.confidence)
    if top.confidence >= ACCEPT_AT:
        return Decision(Verdict.ACCEPT, top.name, top.confidence)
    # Not sure, alone or not: the DM is asked, the top pick first (#2790, Supervisor 2026-11-29).
    return Decision(Verdict.ASK, top.name, top.confidence)
