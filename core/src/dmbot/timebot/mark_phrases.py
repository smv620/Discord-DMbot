"""The DM's clear words that mark today: "today is the 10th day of summer" (#5416, docs/design/
fact_times.md 2.4a, slice 7b).

Like `phrases.find_clock`: no AI, a small and strict list, and a line that sounds like a question, a
wish, a condition, a maybe or a quote is never one. Only a DM's own line is looked at (the caller
checks who is speaking, as for every clock phrase); a player's words, a reader's guess about a
story and the AI never set a mark. The line must start by saying it is today (or tonight, or "it
is") and then name where today sits: a numbered day of a season, the first or last day of one, or a
phase of the moon with the nights from it. "The middle of summer" gives no day to count from, so it
is not a mark.
"""

from __future__ import annotations

import re

from dmbot.timebot import named_times
from dmbot.timebot.marks import Mark
from dmbot.timebot.named_times import NamedTime
from dmbot.timebot.phrases import MAX_WORDS, normalise

# "Today is …", "Tonight is …", "It is …", after at most a filler word ("Okay, today is …").
_SAYS = re.compile(
    r"^(?:(?:ok|okay|so|alright|right|well|and|now)[,.]?\s+)?"
    r"(?:today|tonight|this day|it)\s*(?:is|'s)\s+(?:now\s+)?(?P<rest>.+?)[.!]?$",
    re.IGNORECASE,
)
# Anything that makes the line not a plain statement about today.
_NOT_PLAIN = re.compile(
    r"\b(?:maybe|perhaps|probably|possibly|if|think|thinks|guess|suppose|supposed|should|shall|"
    r"might|could|would|will|not|never|no|isn'?t|wasn'?t|was|were|yesterday|tomorrow|when|once|"
    r"until|unless|because|and|but|or|so|then|while|that|said|says|told|tells|ago|last|next|previous|different|same)\b",
    re.IGNORECASE,
)
_QUOTES = re.compile(r"[\"“”]")
# "the full moon" alone is not a time the reader takes (it needs a lead word), so it is read as
# "under the full moon"; the moon's phase is the one thing said.
_MOON_ALONE = re.compile(r"^(?:the|a)\s+((?:new|full)\s+moon)$", re.IGNORECASE)


def find_mark(line: str) -> NamedTime | None:
    """Where the DM plainly says today sits in a season or a moon, or None. The one place a
    spoken mark is read; the clock's day it pins is the store's to take, under the clock's lock."""
    text = normalise(line)
    if not text or "?" in text or len(text.split()) > MAX_WORDS or _QUOTES.search(text):
        return None
    found = _SAYS.match(text)
    if found is None:
        return None
    rest = found.group("rest").strip()
    if _NOT_PLAIN.search(rest) or re.search(r"[,;:]", rest):
        return None
    alone = _MOON_ALONE.match(rest)
    time = named_times.read(f"under the {alone.group(1)}" if alone else rest)
    if time is None or time.which or time.tied or time.apart:
        return None
    try:
        Mark(1, time)  # (the same check a stored mark gets: it must give a day to count from)
    except ValueError:
        return None
    return time


def read_words(text: str) -> NamedTime | None:
    """The same reading for what the DM types into the Mark today form ("the 10th day of
    summer"): the words may or may not start with "today is", and are held to the same rules."""
    said = normalise(text)
    if not _SAYS.match(said):
        said = f"today is {said}"
    return find_mark(said)


def ordinal(n: int) -> str:
    """1 -> "1st", 2 -> "2nd", 11 -> "11th", 22 -> "22nd"."""
    suffix = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def words(time: NamedTime) -> str:
    """The place a mark names, in the DM's own kind of words ("the 10th day of summer", "the full
    moon", "2 nights after the full moon"): what DMbot says back so the DM can see it understood."""
    if time.cycle == "moon":
        phase = f"the {time.time} moon"
        if not time.nights:
            return phase
        n = abs(time.nights)
        return f"{n} night{'s' if n > 1 else ''} {'after' if time.nights > 0 else 'before'} {phase}"
    if time.edge == "first":
        return f"the first day of {time.time}"
    if time.day is not None:
        return f"the {ordinal(time.day)} day of {time.time}"
    return time.time  # (not a mark: never reached for one)


# Said on the website when the DM's words are not a mark (Discord's own sentence is the same in
# its markdown, `dm_screen/clock_marks.NOT_READ`; a test keeps the examples in step).
NOT_READ_WORDS = (
    "That isn't a day DMbot can mark. Try the 10th day of summer, the first day of winter or "
    'two nights after the full moon. Say just one place, with no "and" or "if".'
)
