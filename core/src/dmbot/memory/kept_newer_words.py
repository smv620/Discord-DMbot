"""The time words of the DM's line about a newer visit kept from the players (#5417, fact_times.md
8, answer 2; moved here by #5418 so the website says them with the same code as Discord's card,
which the domain packages may share and the Discord screens (ui) may not be imported by the web)."""

from __future__ import annotations

from collections.abc import Callable

from dmbot.memory import whereabouts
from dmbot.memory.models import Relation
from dmbot.timebot.calendar import Calendar


def when_words(kept: Relation, calendar: Calendar | None, esc: Callable[[str], str]) -> str:
    """The time part, " (Day 12)": the visit's day when it happened on one known day, else the
    words it was said with (escaped by `esc`: the card's Discord marks, nothing for the website),
    else the day it was noted, else no time (never a guess)."""
    when = ""
    try:
        if (
            kept.when_earliest is not None
            and kept.when_latest is not None
            and kept.when_earliest // whereabouts.MINUTES_PER_DAY
            == kept.when_latest // whereabouts.MINUTES_PER_DAY
            and calendar is not None
        ):
            when = f" ({calendar.words(kept.when_earliest)})"
        elif kept.when_words:
            when = f" ({esc(kept.when_words)})"
        elif kept.learned_game_time is not None and calendar is not None:
            # ("noted", not "learned": the players were not told, the ux-critic)
            when = f" (noted {calendar.words(kept.learned_game_time)})"
    except ValueError:  # (a calendar that no longer reads must never stop the card)
        when = ""
    return when
