"""The guard on a reader's time words (#5398, fact_times.md 2.10): kept only when the text it cites
holds them. Pure: no Discord, no database, no AI.

One rule for the session reader (`claims.when_of`) and the lore reader (`background.when_in_quote`):
the words must be in the text letter for letter, apart from capitals, spacing and the marks around
words, and inside one sentence, so "we rested that day. 2 goblins came" never holds "day 2". DMbot
never stores a time nobody said.
"""

from __future__ import annotations

import re

_SENTENCE_END = re.compile(r"[.!?;]+(?:\s|$)")
_WORD = re.compile(r"[^\W_]+(?:'[^\W_]+)*")


def _words(text: str) -> list[str]:
    # (words and numbers only, in lower case, curly apostrophes as straight ones)
    return _WORD.findall(text.replace("’", "'").replace("‘", "'").casefold())


def holds(text: str, said: str) -> bool:
    """Whether `text` holds the time words `said` inside one of its sentences."""
    want = _words(said)
    if not want:
        return False
    for sentence in _SENTENCE_END.split(text):
        got = _words(sentence)
        if any(got[i : i + len(want)] == want for i in range(len(got) - len(want) + 1)):
            return True
    return False
