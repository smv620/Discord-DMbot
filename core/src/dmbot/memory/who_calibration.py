"""Scoring the "who is he?" rule against the calibration set (#2790, slice 2). Pure: the caller
supplies the predictions (from the AI, or from a stand-in in tests), so this runs with no network.

The set is `tests/fixtures/who_is_it_calibration.json`: invented passages only (never the
owner's campaign), each with the names DMbot knows, the phrase to resolve and the right answer.
The report is what the owner asked for: how often an accepted answer is right, how often the DM
would be asked, and how often a person is kept unnamed, with where each kind of passage landed and
how many passages the text leaves open were accepted (the bar for turning the check on, #2790).
Counts only, so dev1 can post a real run on GitHub without names or text.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from dmbot.memory.who_is_it import NOT_LISTED, Candidate, Decision, Verdict, decide

ASK = "ask"  # the answer of an ambiguous passage: the text does not settle it


@dataclass(frozen=True, slots=True)
class Passage:
    id: str
    text: str  # the passage, up to and including the sentence with the phrase
    phrase: str  # the pronoun or description to resolve
    known: tuple[str, ...]  # names DMbot already knows for the campaign
    answer: str  # the right name, NOT_LISTED, or ASK when the text does not settle it
    kind: str  # pronoun, description, unnamed or ambiguous


@dataclass(slots=True)
class Tally:
    total: int = 0
    right: int = 0

    def add(self, right: bool) -> None:
        self.total += 1
        self.right += int(right)


@dataclass(slots=True)
class Report:
    total: int = 0
    accepted_high: Tally = field(default_factory=Tally)  # accepted ("sure": 80% or more)
    asked: Tally = field(default_factory=Tally)  # "right" = the top pick was the answer
    unnamed: Tally = field(default_factory=Tally)  # "right" = the answer really was not listed
    # Passages the text leaves open: "right" = the DM would be asked, wrong = a name was accepted
    # (an overconfident accept) or the person was made unnamed. An accept here also counts as wrong
    # in its accepted line above.
    ambiguous: Tally = field(default_factory=Tally)
    # The AI call failed or could not be read (#2790 slice 1, the real run): the read would keep
    # the person unnamed and "not checked", so these are counted apart, never as a wrong answer.
    ai_failed: int = 0
    # Passages the text leaves open that were accepted as sure: the check stays off unless 0.
    open_accepted: int = 0
    # Where each kind of passage landed (kind -> outcome -> count): "sure", "asked" or "unnamed".
    kinds: dict[str, Counter[str]] = field(default_factory=dict)
    # The ids of passages accepted as sure but wrong, open ones included, in the set's order: the
    # set is invented, so its ids may be posted, and they say which passage to look at (#2790).
    wrong_sure: list[str] = field(default_factory=list)

    def counts(self) -> dict[str, tuple[int, int]]:
        """(total, right) for each outcome: the only thing a GitHub post needs."""
        return {
            "accepted_high": (self.accepted_high.total, self.accepted_high.right),
            "asked": (self.asked.total, self.asked.right),
            "unnamed": (self.unnamed.total, self.unnamed.right),
            "ambiguous": (self.ambiguous.total, self.ambiguous.right),
        }


def load(path: Path) -> list[Passage]:
    rows = json.loads(path.read_text(encoding="utf-8"))
    return [Passage(**{**row, "known": tuple(row["known"])}) for row in rows]


def tally(report: Report, passage: Passage, decision: Decision | None) -> None:
    """Add one passage's outcome to `report`. `decision` None: the AI call failed (`ai_failed`)."""
    report.total += 1
    if decision is None:
        report.ai_failed += 1
        return
    left_open = passage.answer == ASK
    if left_open:
        report.ambiguous.add(decision.verdict is Verdict.ASK)
        if decision.verdict is Verdict.ACCEPT:
            report.open_accepted += 1
    match decision.verdict:
        case Verdict.ACCEPT:
            report.accepted_high.add(decision.name == passage.answer)
            if decision.name != passage.answer:
                report.wrong_sure.append(passage.id)
        case Verdict.ASK:
            if not left_open:
                report.asked.add(decision.name == passage.answer)
        case Verdict.UNNAMED:
            if not left_open:
                report.unnamed.add(passage.answer == NOT_LISTED)
    report.kinds.setdefault(passage.kind, Counter())[LANDED[decision.verdict]] += 1


# The per-kind report's words for each outcome: an accepted answer is a "sure" one (#2790).
LANDED = {Verdict.ACCEPT: "sure", Verdict.ASK: "asked", Verdict.UNNAMED: "unnamed"}
KINDS = ("pronoun", "description", "unnamed", "ambiguous")


def kind_lines(report: Report) -> list[str]:
    """Where each kind of passage landed, one line per kind with any passages: counts only."""
    out = []
    for kind in (*KINDS, *sorted(set(report.kinds) - set(KINDS))):
        landed = report.kinds.get(kind)
        if landed:
            parts = ", ".join(f"{word} {landed[word]}" for word in LANDED.values())
            out.append(f"  {kind}: {parts}")
    return out


def score(passages: list[Passage], predict: Callable[[Passage], list[Candidate]]) -> Report:
    report = Report()
    for passage in passages:
        tally(report, passage, decide(predict(passage)))
    return report


# The bar for turning the who-is-it check on (Supervisor's rulings on #2790, 2026-11-25 and
# 2026-11-29): an accepted ("sure") answer must be right this often, and no passage the text leaves
# open may be accepted. Only sure answers are kept; everything else is asked, so the "likely" band
# of the first rule is not used.
SURE_BAR = 0.90
LIKELY_LINE = "likely: not used (only sure answers are kept; the rest are asked)"


@dataclass(frozen=True, slots=True)
class Bar:
    """Accepted answers against their bar: `share` None when the run accepted nothing."""

    name: str
    right: int
    total: int
    bar: float

    @property
    def share(self) -> float | None:
        return self.right / self.total if self.total else None

    @property
    def met(self) -> bool | None:
        share = self.share
        return None if share is None else share >= self.bar

    def line(self) -> str:
        """ "sure: 18 of 19 right (95%), bar 90%: met" (counts only, safe to post on GitHub)."""
        share = self.share
        if share is None:
            return f"{self.name}: none accepted, bar {self.bar:.0%}: nothing to judge"
        verdict = "met" if self.met else "NOT met"
        return (
            f"{self.name}: {self.right} of {self.total} right ({share:.0%}), "
            f"bar {self.bar:.0%}: {verdict}"
        )


def sure_bar(report: Report) -> Bar:
    return Bar("sure", report.accepted_high.right, report.accepted_high.total, SURE_BAR)


def open_line(report: Report) -> str:
    """One line, counts only, e.g. "open passages accepted: 0 of 17, bar 0: met"."""
    verdict = "met" if report.open_accepted == 0 else "NOT met"
    return (
        f"open passages accepted: {report.open_accepted} of {report.ambiguous.total}, "
        f"bar 0: {verdict}"
    )


# A set's own short ids ("c07"). The tool takes any set's path, and an id is free text in its
# file, so only an id of this shape is printed for a post; any other is only counted.
POSTABLE_ID = re.compile(r"[a-z]\d{2,3}")


def wrong_sure_line(report: Report) -> str:
    """The set's ids of the sure answers that were wrong, e.g. "wrong when sure: c07, c41", or
    "none". Ids only: never a passage, a name or the AI's words."""
    shown = [i for i in report.wrong_sure if POSTABLE_ID.fullmatch(i)]
    hidden = len(report.wrong_sure) - len(shown)
    parts = shown + ([f"{hidden} more (ids not shown: not a set's short id)"] if hidden else [])
    return "wrong when sure: " + (", ".join(parts) or "none")


def ready(report: Report) -> bool:
    """Whether this run clears the bar for the check (#2790): sure met, no open passage accepted
    and no failed call (a run with failures is rerun, never judged). A run that accepted nothing
    is not ready either: there is nothing to judge "sure" on. An open passage kept unnamed is not
    an accept, so it does not stop the check (it shows as a wrong line under "ambiguous")."""
    return bool(sure_bar(report).met) and report.open_accepted == 0 and not report.ai_failed
