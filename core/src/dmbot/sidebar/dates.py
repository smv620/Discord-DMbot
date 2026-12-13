"""The calendar facts a date question is answered from (#5465): DMbot's own lines for the
campaign's calendar, sent to the AI only when the question is about dates, and the one sum it
may be asked (days until a named month or festival) worked out here, never by the AI.

Names, counts and order only: never the text of a setting. Pure: no Discord, no database."""

from __future__ import annotations

import re
from collections.abc import Sequence

from dmbot.timebot import calendar as cal
from dmbot.timebot import calendar_setting
from dmbot.timebot import layout as lay
from dmbot.timebot.calendar import Calendar
from dmbot.timebot.clock import MINUTES_PER_DAY, day_of
from dmbot.timebot.split import Group

# Words that make a question about dates or the calendar. The calendar's own month and festival
# names count too (see `_names_in`), so "when is Midsummer?" needs no cue word.
_CUES = re.compile(
    r"\b(date|dates|calendar|month|months|season|seasons|week|weeks|tenday|tendays|year|years|"
    r"today|tomorrow|yesterday|holiday|holidays|festival|festivals|leap|weekday|weekdays|"
    r"when is|what day|which day|how many days|days? (?:until|till|left)|"
    r"how (?:long|far) (?:is it )?(?:until|till|to))\b",
    re.IGNORECASE,
)
# "until Midsummer": the sum is worked out only when the words after "until" are just a part's
# name (an optional "the"), never "until the 3rd of Mirtul", which would be counted to the 1st.
_UNTIL = re.compile(
    r"\b(?:until|till|before)\s+(?:the\s+)?(?P<name>[\w' -]+?)\s*[?.!]*$", re.IGNORECASE
)
_SEARCH_YEARS = 3  # a name is looked for in this year and the next few (more for an extra day)


def _layout(calendar: Calendar) -> tuple[lay.Layout, lay.Start] | None:
    return calendar_setting.layout_and_start(calendar)  # (the one place that knows Harptos)


def _names_in(question: str, layout: lay.Layout, *, weekdays: bool = False) -> list[str]:
    """The calendar's own part names (and extra day, and with `weekdays` its weekday names) the
    question says, as written."""
    low = question.casefold()
    names = [p.name for p in layout.parts]
    if layout.leap is not None:
        names.append(layout.leap.name)
    if weekdays:
        names.extend(layout.weekdays)
    return [n for n in names if re.search(rf"\b{re.escape(n.casefold())}\b", low)]


def asks_about_dates(question: str, calendar: Calendar) -> bool:
    """True for a question about dates or the calendar: a cue word, or a name from the calendar."""
    if _CUES.search(question):
        return True
    found = _layout(calendar)
    return found is not None and bool(_names_in(question, found[0], weekdays=True))


def days_until(question: str, calendar: Calendar, minute: int | None) -> str | None:
    """ "Midsummer is in 212 days (Midsummer, 1493 DR)": the sum for "how long until
    Midsummer?", worked out from the calendar. None when the question names no part of this
    calendar, there is no clock, or it is not that kind of question."""
    found = _layout(calendar)
    asked = _UNTIL.search(question)
    if found is None or minute is None or asked is None:
        return None
    layout, start = found
    wanted = asked["name"].strip().casefold()
    name = next((n for n in _names_in(wanted, layout) if n.casefold() == wanted), None)
    if name is None:
        return None
    today = day_of(minute)
    try:
        here = layout.date_of(today, start)
        reach = max(_SEARCH_YEARS, layout.leap.every + 1 if layout.leap else 0)
        for year in range(here.year, here.year + reach):
            try:
                number = layout.day_number_of(
                    year, name, 1 if _is_month(layout, name) else None, start
                )
            except ValueError:
                continue  # (an extra day in a year that has none)
            if number >= today:
                away = number - today
                when = _cal_words(calendar, number)
                if away == 0:
                    return f"{name} is today."
                if away == 1:
                    return f"{name} is tomorrow ({when})."
                return f"{name} is in {_plural(away)} ({when})."
    except ValueError:
        return None
    return None


def _is_month(layout: lay.Layout, name: str) -> bool:
    part = next((p for p in layout.parts if p.name == name), None)
    return part is not None and not (part.kind == lay.FESTIVAL and part.days == 1)


def _plural(n: int) -> str:
    return "1 day" if n == 1 else f"{n} days"


def _cal_words(calendar: Calendar, day_number: int) -> str:
    return calendar.words((day_number - 1) * MINUTES_PER_DAY)


def summary(calendar: Calendar, minute: int | None, group: str = "") -> str:
    """The short CALENDAR summary every prompt carries (#5465, second amendment): the calendar's
    name, today, the year's length and how many months or seasons and festival days it has. A
    campaign on Days gets one line; with no `minute` (no clock, or a split party) no today. It
    changes only when the day does, so it sits in the system text where caching keeps it cheap."""
    found = _layout(calendar)
    # A split party's table is told only the asker's own group's day, by that group's name, so it
    # never reads as the whole party's (#5469 5b).
    who = f"{group} is on" if group else "Today is"
    if group:
        who = f"“{group}” is on"
    tail = " Here “today” means that group's day, not the whole party's." if group else ""
    if found is None:
        today = f" {who} Day {day_of(minute)}.{tail}" if minute is not None else ""
        return f"CALENDAR (DMbot's own): this campaign counts days: Day 1, Day 2, and so on.{today}"
    layout, _ = found
    festivals = sum(1 for p in layout.parts if p.kind == lay.FESTIVAL)
    months = len(layout.parts) - festivals
    head = f"CALENDAR (DMbot's own): {layout.name} calendar."
    if minute is not None:
        head += f" {who} {calendar.words(minute)}.{tail}"
    days = sum(p.days for p in layout.parts)
    return (
        f"{head}\n{days} days in a year: {months} months or seasons and {festivals} festival "
        "days. Full list: 📅 Show calendar"
    )


def section(question: str, calendar: Calendar, minute: int | None) -> str | None:
    """The CALENDAR part of the prompt, or None when the question is not about dates. `minute`
    None leaves out today (no clock, or a split party: a group's time is the DM's)."""
    if not asks_about_dates(question, calendar):
        return None
    if calendar.kind == cal.DAYS:
        lines = ["This campaign counts days: Day 1, Day 2, and so on."]
        if minute is not None:
            lines.append(f"Today is Day {day_of(minute)}.")
    else:
        lines = calendar_setting.reference_lines(calendar, minute)
    worked = days_until(question, calendar, minute)
    if worked is not None:
        lines.append(f"WORKED OUT BY DMBOT, use it as it is: {worked}")
    return "CALENDAR (DMbot's own; answer date questions only from this):\n" + "\n".join(lines)


CALENDAR_RULES = """

15. A CALENDAR section is DMbot's own calendar. Answer a question about the date, the months, \
the festival days, the leap day or the weekdays from it alone, with SOURCE "your calendar" and \
CONFIDENCE confident. Never work out a date sum yourself: use the line "WORKED OUT BY DMBOT" \
as it is, or say "I can't work that out. Ask for a month or festival by name, like \
'how long until Midsummer?'" \
For a day-count calendar, say it counts days. For "explain the calendar" give one short line (how \
many months and festival days, the leap rule, today) and end with "The 📅 Show calendar button \
under the clock shows all of it." Never say what a month or festival means. At the table you \
may give the date and the calendar's layout, never the exact time of day."""


def own_group_day(
    calendar: Calendar, groups: Sequence[Group], position: int | None, *, players_see: bool
) -> tuple[Calendar, int, str] | None:
    """A split party's table question (#5469 5b): the asker's own group's day, by that group's
    current name, as (calendar, the minute its day starts, name). Only where the players are
    already shown that group's line (`players_see`: the table's chat exists), only for the one
    group the asker is known to be in, and only the day: the minute is moved back to the day's
    start, so no hour is ever told. Anything else is None ("That's one for your DM")."""
    if not players_see or position is None:
        return None
    group = next((g for g in groups if g.position == position), None)
    if group is None:
        return None
    return calendar, (day_of(group.clock.minute) - 1) * MINUTES_PER_DAY, group.name
