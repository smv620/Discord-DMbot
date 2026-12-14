"""MapBot's "how far" and "which way" answers in the sidebar (#4670, MapBot layers slice 4b;
docs/design/mapbot_layers.md §9; Supervisor's ruling on #4670), behind DMBOT_MAP_MEASURE.

A thin layer in front of the answer engine: a question in one of `maps.measure_phrase`'s strict
shapes, about two kept places, is answered by code from the kept maps (no AI call, no cost); any
other question, or one about names that aren't both kept places, goes to the engine as before.
Because the answer comes back as an ordinary `Answer`, every path the sidebar already has applies
unchanged: the table's chat or the DM's private chat, the transcript's lines, consent asked again.

Who sees what (the ruling's condition): a question asked at the table (`table=True`) is answered
from the table's maps and the places shown to the players only, whoever asked it, so a DM-only
map's pins, scale and distances never reach a player; a DM's private question uses every map
DMbot may use, and carries the Maps page's link. The one exception (#4676): the DM's own table
question that the table's maps can't answer is answered to the DM privately (`one_for_dm`), and
the table hears only that it was sent, whether or not a hidden map has the answer. So does the
DM's table question naming a kept place the players haven't been shown (#4692), even when the
table's maps hold the others; a player's goes the usual way, with no hint."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from dmbot.maps import measure_phrase
from dmbot.maps import measure_words as words
from dmbot.sidebar.answer import ONE_FOR_DM, Answer

log = logging.getLogger(__name__)

PROMPT_VERSION = "map-measure-1"  # no prompt: the words are code's (`maps/measure_words.py`)

Measure = Callable[[Any, measure_phrase.Asked, bool], Awaitable[str | words.NotShown | None]]


def _restated(asked: measure_phrase.Asked) -> str:
    """The question as the transcript keeps it."""
    if asked.kind == measure_phrase.WHERE:
        return f"where is {asked.a}"
    if asked.kind == measure_phrase.FAR:
        return f"how far from {asked.a} to {asked.b}"
    if asked.kind == measure_phrase.LONG:
        return f"how long from {asked.a} to {asked.b}"
    return f"which way is {asked.a} from {asked.b}"


class MapMeasuring:
    """An `Answerer` that answers map questions itself and passes the rest on."""

    def __init__(
        self,
        inner: Any,
        measure: Measure,
        *,
        on: Callable[[], bool],
        maps_page: Callable[[], str] = lambda: "",
        where_on: Callable[[], bool] = lambda: False,
    ) -> None:
        self.inner = inner
        self._measure = measure
        self._on = on
        self._maps_page = maps_page
        # ("where is X" from the DM's outlines, #5536: needs DMBOT_MAP_LAYERS as well as `on`,
        # DMBOT_MAP_MEASURE; every "where is …" then costs one database read before the engine)
        self._where_on = where_on

    async def answer(
        self, campaign: Any, question: str, *, asker_id: int, scene: str, table: bool = False
    ) -> Any:
        asked = measure_phrase.read(question, where=self._where_on()) if self._on() else None
        if asked is not None:
            # The plan's check comes first, as for any answer (an engine without one has none).
            check = getattr(self.inner, "_gate", None)
            refused = await check(campaign, asker_id) if check is not None else None
            text = None
            is_dm = asker_id in getattr(campaign, "dm_user_ids", ())
            if refused is None and asked.kind == measure_phrase.LONG and not (is_dm and not table):
                # (#4260: travel time is the DM's, as the SRD's travel entries are. A player gets
                # "That's one for your DM." before any map is read; the DM at the table gets it
                # privately, re-asked with every map. A player's question of this shape that isn't
                # about places ("from level 3 to level 4") is told the same, on purpose: asking the
                # store first would hint, by its answer or its time, at which names are places.)
                if is_dm:
                    return Answer(
                        text=ONE_FOR_DM, in_game=False, question=_restated(asked), model="",
                        prompt_version=PROMPT_VERSION, one_for_dm=True, parts=(ONE_FOR_DM,),
                    )  # fmt: skip
                return Answer(
                    text=ONE_FOR_DM, in_game=table, question=_restated(asked), model="",
                    prompt_version=PROMPT_VERSION, parts=(ONE_FOR_DM,),
                )  # fmt: skip
            if refused is None:
                try:
                    got = await self._measure(campaign, asked, not table)
                    if isinstance(got, words.NotShown):
                        # (#4692: a place the players haven't been shown. A player's question goes
                        # the usual way, never hinting at it; the DM's goes privately, re-asked
                        # with every map, and the table hears only "Sent to the DM privately".)
                        if table and is_dm:
                            # (the text is only a fallback, should the table's DM list and the
                            # campaign's ever differ: the table's own words, no hint at a place)
                            return Answer(
                                text=ONE_FOR_DM, in_game=False, question=_restated(asked),
                                model="", prompt_version=PROMPT_VERSION, one_for_dm=True,
                                parts=(ONE_FOR_DM,),
                            )  # fmt: skip
                        got = None
                    text = got
                    if table and text is not None and not words.measured(text) and is_dm:
                        # (#4676, Supervisor's ruling on #4691: the DM asked at the table and the
                        # table's maps can't answer. Always the DM's alone, whatever the DM's maps
                        # hold: the sidebar re-asks privately with every map DMbot may use (the
                        # figure, or the DM's own miss words with the fix), and the table hears
                        # only "Sent to the DM privately", the same whether or not a hidden map
                        # exists. The table's own miss is the text, should the table's DM list
                        # and the campaign's ever differ.)
                        return Answer(
                            text=text, in_game=False, question=_restated(asked), model="",
                            prompt_version=PROMPT_VERSION, one_for_dm=True, parts=(text,),
                        )  # fmt: skip
                except Exception as exc:  # (never fatal: the usual answer goes on)
                    log.warning("Map answer failed (%s)", type(exc).__name__)
            if text is not None:
                page = self._maps_page() if not table else ""
                shown = f"{text}\n{words.LINK}: {page}" if page else text
                restated = _restated(asked)
                # A DM's private answer may come from a DM-only map: it is never written to the
                # raw transcript, which the players may read (`in_game` False: the question line
                # is kept, the answer is not). The table's answer is from the table's maps.
                return Answer(
                    text=shown, in_game=table, question=restated, model="",
                    prompt_version=PROMPT_VERSION, sources=("a kept map",), parts=(shown,),
                )  # fmt: skip
        return await self.inner.answer(
            campaign, question, asker_id=asker_id, scene=scene, table=table
        )

    def __getattr__(self, name: str) -> Any:
        # (anything else the sidebar reads from its engine is the engine's own; never `inner`
        # itself, which would loop before it is set)
        if name == "inner":
            raise AttributeError(name)
        return getattr(self.inner, name)
