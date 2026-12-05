# When it happened and when it was learned

**Status:** binding, revision 2 proposed (Expert, 2026-12-05, for #5386). Supervisor accepted
revision 1 on #5359 (2026-11-27). Revision 2 follows the owner's decision of 2026-12-05: the
seasons and the moon's phases are put in order with no calendar set up. It changes 2.2, 2.4, 2.5,
2.6, the storage and the slices, and adds 2.4a; section 9 lists the changes. Worked through with
GraphEngineer by message for revision 1; what it told me about the code is marked
"(GraphEngineer)". Dates in a campaign's own calendar are read as [`calendars.md`](calendars.md)
says.

**In one line:** a fact about where someone was carries two times: when it happened in the story,
and when the table learned it. DMbot keeps both, never invents either, and works out "last known
in" from when it happened.

## 1. The problem

A DM is asked to confirm "Mara was last seen in Bryn Shander". The words claim something about
*now*, and by the time the DM answers, Mara may have moved. The party may also have only been
*told* about an old visit: on Day 10 they learn Mara was in Bryn Shander on Day 2. Today DMbot has
one time for that fact, the session it was said in, so an old visit learned late can look like the
newest.

**What exists:**

- PR #4571 (open, held for dev1's before-and-after run) already asks whether a **visit** happened
  and works out "last seen in" as the newest confirmed visit, ordered by session and line. That
  order is the order *learned*.
- `memory_relations` has `from_session_at`, `to_session_at`, `from_game_time` and `to_game_time`.
  Only quest time limits write the game-time pair (`memory/thread_parts.py`); a visit confirmed
  from a session claim sets `from_session_at` and no game time (GraphEngineer).
- The game clock is one number, minutes since Day 1 (`timebot/clock.py`). The clock's log gives
  the game minute of any spoken line (`timebot/stamp.py`, `game_time_at`), or "not known".
- A calendar gives that number words: "Day 12" or a Harptos date (`timebot/calendar.py`).
- A connection the players can see has **no knower rows**: shown means the party knows it. Knower
  rows are written only for held-back facts (a split party, the DM's pick of who knows, backstory,
  secrets), and carry only `created_at` (GraphEngineer).

## 2. The decision

### 2.1 Two times, on the fact

| Time | What it means | Where it is kept |
|---|---|---|
| **Happened** | when, in the story, the visit took place | new columns on the fact (2.2) |
| **Learned** | when the table learned it | `from_session_at` (as now) and a new `learned_game_time` on the fact |

My first draft put "learned" on the knower rows, because it differs per knower. That fails for the
common case: a shown fact has no knower rows. So the fact carries its own learned time, and a
knower row carries one only when it differs (a split party, someone told later; slice 6).

### 2.2 "Happened" is words first, numbers only when code can work them out

| Column on `memory_relations` | Holds |
|---|---|
| `when_words` | the story's own words, as said: "two days ago", "last winter", "" |
| `when_earliest`, `when_latest` | game minutes it happened between; either may be empty |
| `when_in` | where it sits inside a named time, when the words say so and no day can be counted: "the 2nd day of summer", "the full moon" (2.4a); empty otherwise |
| `when_from` | how DMbot knows: `said` (a date was said), `worked_out` (counted from the clock), `seen` (it happened as it was learned), `dm` (the DM set it), or "" (not known) |
| `learned_game_time` | the game minute when it was learned; empty when the clock did not know |

- **Nothing happens after it was learned.** So `when_latest` is never later than
  `learned_game_time`. With no time words at all, that one bound is still true and still useful.
- **`from_game_time`** is set to `when_earliest` only when the day is known, so the "as it stood
  on Day N" lookups (`memory/recall.py`) stay right. Otherwise it stays empty, which every reader
  already takes as "not known".
- The columns are on every fact, but only visits use them in this design. A death, a hand-over
  or a promise can use them later, with its own ruling.

### 2.3 Seen or told

The reader says which, and code never guesses:

| The reader's `when` | Meaning | What DMbot does |
|---|---|---|
| `seen` | it happened as the table watched: the party went there, met them there | happened = learned |
| time words | a report of the past: "two days ago", "on Day 2", "last winter" | kept as said; turned into days when code can (2.4) |
| nothing | the lines give no time | happened is not known, but no later than learned |

- `seen` is the reader's judgement, so it is quote-checked like any reader field, and the DM can
  change it (GraphEngineer).
- A visit with **no time words keeps #4571's order** (by session and line). Only words that say
  "this was in the past" put a visit before the moment it was learned. Being held back needs
  evidence; otherwise nothing changes from #4571.

### 2.4 Code turns words into days, never the AI

A small, strict, pure parser, in the style of `timebot/phrases.py` and `timebot/durations.py`:

- "N days ago", "N weeks ago", "yesterday", "last night", "this morning", "today";
- "Day N", or a date of the campaign's own calendar ([`calendars.md`](calendars.md)). A date
  with no year is its last coming at or before the moment it was learned.

When the clock knew the game minute at that line, the parser gives a day and `when_from` is
`worked_out`. The card says "about" and shows the words beside it. With no clock at that line,
nothing gets a number.

Words that name a season or a phase of the moon are read next (2.4a). Anything else ("years ago",
"long ago", "before the war") stays as words, with no number and no order.

### 2.4a The seasons and the moon, with no calendar (owner, 2026-12-05)

"The 2nd day of summer" comes before "the 3rd day of summer", and within one moon the new moon
comes before the full moon. DMbot knows that with no setup. It is an **order inside a named time**, kept beside the
words; it is never a day number DMbot made up.

**The words DMbot knows, built in** (one pure list in `timebot`, never a calendar the DM picks):

| Cycle | Its times, in order | Also read as |
|---|---|---|
| The seasons | spring, summer, autumn, winter | "fall" is autumn; "midsummer" and "midwinter" are the middle of that season |
| The moon | new moon, waxing moon, full moon, waning moon | "dark of the moon" is the new moon; a waxing or waning crescent, quarter or gibbous moon is waxing or waning |

**Where inside the time,** when the words say:

- a day: "the 2nd day of summer", "the first day of winter", "the last day of spring";
- a part: early, the middle, late ("early summer", "the end of autumn");
- beside a moon phase: "3 nights after the full moon", "the night before the new moon".

**Strict, like every reader in `timebot`:** a season word is read only inside a time phrase ("in
the fall", "last spring", "the 2nd day of summer"). "The fall of the city", "a hot spring" and a
bare "half moon" are never read. Two times in the words are none.

**Which one.** The words say which summer, and DMbot keeps that as said:

| Said | Kept as |
|---|---|
| "summer", "the summer", "this summer", "that summer" | the one meant by the speaker, no more known |
| "last summer" | "last" |
| "two summers ago", "three winters back" | that many ago |

DMbot never decides that "last summer" and "this summer" are the same summer, or different ones.

**When two times are the same summer (or the same moon).** All three must hold:

1. the same season, or the same phase of the moon;
2. the same "which one" words;
3. they were learned close together: in the same session, or, where the game clock knew both
   moments, no more than **30 game days** apart for a season and **7 game days** apart for the
   moon.

The two numbers are DMbot's own stated limits (a season does not come round again within 30 days,
nor a moon within 7). They are constants in one place, and the DM can always say otherwise with
📅 Change when (2.7).

**What is ordered, once they are the same one:**

| Two times | Order | How far apart |
|---|---|---|
| two days of one season ("2nd day", "3rd day") | by the day | known: 1 day |
| the first day, a day, the last day | first, then any day, then last | not known |
| early, the middle, late | in that order | not known |
| a day against early, middle or late | not ordered | |
| two different phases, tied to one moon (below) | new, waxing, full, waning | not known |
| nights counted from one phase ("3 nights after the full moon", "5 nights after"; the night before the new moon, then the new moon) | by the count | known |

**Two different phases are ordered only when something ties them to one moon** (Supervisor,
2026-12-05). The seasons and the moon are both cycles, so they get the same rule: "the last new
moon" against "the last full moon" comes out either way, depending on where the moon is now. They
are tied when:

- the words tie them: "that same moon", "the full moon after it"; or
- a mark, or the game clock, places both in one cycle.

**What is never ordered:** two different seasons (summer against winter: DMbot does not know
where the year turns), two different phases of the moon that nothing ties together, two summers
with different "which one" words, or times learned too far apart to be the same one. Those stay
as words.

**A campaign's calendar wins.** When the campaign's calendar has a part with that name (the
ready-made four seasons, or a homebrew "Summer" of 60 days), the calendar reads the date and
gives a real day ([`calendars.md`](calendars.md)), and this section is not used for that word.
A calendar with no such part (Harptos has months, not seasons) leaves the built-in words working.
The moon is always the built-in one.

**"Today is the 10th day of summer."** When the DM says or sets where today sits in a season or
the moon, DMbot keeps that mark beside the game clock: this game day is the 10th day of summer.
From then on a day of that same summer is a real game day (the 2nd day of summer is 8 days before
the mark), with `when_from` `worked_out`, and it is ordered against everything else by 2.5's first
rule. Only the DM's clear words or button set a mark, as for every clock change; a player's words
or a reader never do. A mark is used only for times that are the same summer as it, by the three
tests above.

### 2.5 How "last known in" is worked out

For one mover, over its confirmed visits, in this order:

1. **By when it happened**, where the two ranges do not overlap.
2. **Else by where they sit in the same named time** (2.4a): the 2nd day of summer before the 3rd,
   the new moon before the full moon of that same moon.
3. **Else by when it was learned** (#4571's order: session, then line; an upload's by when it was
   kept), but only between visits that are `seen` or have no time words.
4. **A told visit whose time DMbot cannot place** never ends or replaces another visit. It goes
   straight to history ("was in Targos, last winter"). If it is the mover's only visit, it is the
   last known, shown with its words.
5. **Two visits nothing orders** are both "was in", and neither is the newest (#4571's rule A).
6. An upload's visit has no learned game time; it ranks below any visit that has one
   (GraphEngineer).

Rule 2 orders told visits among themselves. It does not place one against a visit the table saw:
"the 3rd day of summer" is after "the 2nd day of summer", but DMbot still does not know whether
either is before last session, unless a mark (2.4a) makes them real days. So two told visits in
one summer sit in history in the right order, and rule 4 still holds for both.

Rule 4 is the owner's "never move someone back". Its cost: a true newer report with no usable time
("he was in Targos last week", no clock running) does not move the mover. The DM sees it on the
card and can set when (2.7). DMbot never moves someone on a guess.

Everything else in #4571 stays: a hidden visit never makes a visible one history, ❌ ends nothing
else, a place inside the other is one place.

### 2.6 What the DM is asked

Plain words, one question, the same three answers as #4571 (✅ it happened, ❌ it never happened,
🤫 it happened but keep it from the players):

| Case | The card |
|---|---|
| seen | 🗺️ **The party** went to **Bryn Shander** on **Day 10** (session of 15 Nov)? |
| a date said | 🗺️ **Mara** was in **Bryn Shander** on **Day 2**? The party learned it on Day 10 (session of 15 Nov). |
| worked out | 🗺️ **Mara** was in **Bryn Shander** about **Day 8** ("two days ago", said on Day 10)? |
| a season or the moon | 🗺️ **Mara** was in **Bryn Shander** on **the 2nd day of summer**? Said in the session of 15 Nov. |
| words only | 🗺️ **Mara** was in **Bryn Shander** **years ago**? Said in the session of 15 Nov. |
| no time | 🗺️ **Mara** was in **Bryn Shander** at some point? Learned in the session of 15 Nov. |

A season or moon time is shown in the story's own words, never as a day number, unless a mark
made it one. Where two visits in a list are a known number of days apart, the later one says so:
"was in Targos, the 3rd day of summer (the day after)".

Days are shown in the campaign's calendar words. With no clock, the day parts are left out and the
session's date stands alone, as in #4571.

### 2.7 What the DM can change

One more button on a kept visit, on Discord's card and the website's: **📅 Change when**. It
offers a day, "as it was learned", or "not known". For a season or moon time it also offers "a
different summer" (or moon), which stops DMbot ordering it with the others. The answer is written with `when_from` `dm`,
and the mover's visits are put in order again from the start (slice 4). The DM's word outranks the
reader's and the parser's.

### 2.8 The words everywhere else

- **"Was last seen in" leaves the shown words.** Each visit reads "was in **X**" with its time.
- The worked-out line reads "**Last known in X** (Day 10)", or "(learned Day 10)" when only that
  is known. This is the owner's "was known to be in".
- The stored word stays `LAST_SEEN`, as #4571 keeps it, so no reader of the graph changes.

### 2.9 Who knows it

- "Last known in" is worked out from the visits a viewer may see. The players' line uses shown
  visits only; #4571's rule that a hidden visit never makes a visible one history already keeps
  that line right.
- A split party, or a character told later, learned it at another time. Those knower rows get
  their own `learned_session_at` and `learned_game_time` (slice 6), for
  [`party_knowledge.md`](party_knowledge.md)'s "who knows what". Empty means "as the fact says".

### 2.10 What the readers extract

- One optional field on a claim, `when`: the lines' own time words, and whether it was `seen`.
- It is stored in its own claims columns, never in `details`: `details` feeds the shown label and
  `knows_how`, so time words there would leak into what is shown (GraphEngineer).
- The words must be in the cited lines, or they are dropped (the guard every reader field has).
- The readers are told: give the words as said, never a date you worked out; say nothing when the
  lines say nothing. Lengths stay targets, never checks.
- The prompt version is bumped, so the sample is scored before and after.
- The lore reader gives the same field. A document's "two days ago" has no clock to count from,
  so it stays as words unless it names a day.

## 3. Rules to keep

1. DMbot never invents a time. A missing time is "not known", said plainly.
2. The AI gives words; only code gives a number, and only from the game clock.
   An order inside a season or a moon (2.4a) is worked out by code too, and is never turned into a
   day number unless the DM's mark gives one.
3. Nothing is recorded as happening after it was learned.
4. A visit learned late never moves someone back, and a told visit DMbot cannot place never moves
   anyone at all.
   Two different seasons, or two summers DMbot cannot tell are the same, are never put in order.
5. The DM is asked whether a visit happened, never where someone is now.
6. "Last known in" is worked out. It is never asked and never typed in.
7. A hidden visit never changes what the players can see.
8. Everything is one campaign's: the new columns sit on rows that are already isolated, backed up
   and moved with the campaign.

## 4. Alternatives rejected

- **Only reword the question to "was known to be in".** The words improve, but an old visit
  learned late still becomes the newest.
- **One time, the game day it was said.** That is the learned time. It cannot tell "we saw her
  today" from "she was there last week".
- **Learned time only on knower rows.** A shown fact has none.
- **A separate table of sightings.** A visit is already a fact, with its confirm, Undo, hiding,
  backup and isolation. A second home for it would need all of those again.
- **Let the AI work out the day.** A wrong sum would be stored as a fact. The clock arithmetic is
  already in code and tested.
- **Ask the DM for a day on every visit.** One tap must stay one tap; the day is offered, never
  required.
- **Change #4571 first.** Its order is this design's second tier, unchanged. Holding it delays a
  fix that is already built.

## 5. Risks

- **The reader marks a told visit as `seen`.** It would move the mover. It is quote-checked, shown
  on the card, and the DM can change it. The sample key should hold a told visit to score this.
- **The clock is often not running**, above all in imported sessions (GraphEngineer: usually no
  clock row). Then nothing gets a number, and the design falls back to #4571's order plus rule 3.
  It is never worse than #4571.
- **Stored ends go stale** when a day changes. Ends are written on the rows, not worked out on
  read, and there is no settle-from-scratch today (GraphEngineer). Slice 4 adds one.
- **The prompt change moves other counts.** Scored before and after, as for every reader change.

## 6. Storage

- **`memory_relations`:** `when_words`, `when_earliest`, `when_latest`, `when_from`,
  `learned_game_time`, and `when_in`.
- **`when_in`** is one small JSON value, checked by the pure code that wrote it: the cycle (season
  or moon), the time in it, the day or part or count of nights when said, and the "which one"
  words. It is read whole and compared in code (`memory/whereabouts.py`), never searched in SQL,
  so it is one value and not five columns. Empty for every fact with no such words.
- **`game_clocks`:** the DM's marks ("this game day is the 10th day of summer"), a short list
  beside the calendar columns, at most one per cycle and "which one".
- **`memory_claims`:** `when_said`, `when_seen`.
- **`memory_knowers`** (slice 6): `learned_session_at`, `learned_game_time`.
- Columns only, added with defaults, so the migration updates no rows and opens no row-level
  security. No new table, so nothing new for the isolation list, the campaign-move cascade or
  `campaigns/tables.py`.
- The backup reads and checks the new columns, and an older backup loads with them empty
  (`memory/backup.py`, as for `described` in #5173). The change log's column lists gain them
  (`memory/_changes.py`).

## 7. Slice order

1. **#4571 merges as it is.**
2. **Storage and the learned time.** The migration; `claims.confirm` writes `learned_game_time`
   from the claim's lines and the clock log; the card and the website show "learned …". No reader
   change, no change of order.
3. **The reader's `when`.** The claim columns, the instructions, the quote check, the pure parser,
   and the card's wordings. Scored before and after. The parser tries the campaign's calendar
   first, then the built-in season and moon words (slice 3a), and fills `when_in`.
   - **3a (CloudDev-lead, `timebot`, pure, first):** the built-in words, the strict reader for
     them, the "same one" tests with their two limits, and the comparison. No storage.
4. **The order.** The happened tier in front of #4571's comparison, then the named-time tier
   (2.5 rule 2), rule 4, and a `resettle(mover)` that clears the "moved" ends on a mover's visits
   and replays them.
5. **📅 Change when**, on Discord and the website together.
6. **Per-knower learned times**, with the party-knowledge slices.
7. **The DM's marks** ("today is the 10th day of summer"), in two parts:
   - **7a (CloudDev-lead, `timebot`, pure, with or right after 3a):** the mark's shape, its
     checks, and turning a time of the same summer into a game day. No storage. It touches none
     of GraphEngineer's files, so it starts now.
   - **7b (after slice 4):** the clear phrase and a button on the clock card, on Discord and the
     website together, the `game_clocks` value, and the parser using a mark (CloudDev-lead for
     `timebot` and the screens, GraphEngineer for the parser's use of it).

## 8. Questions answered (Supervisor, #5359, 2026-11-27)

1. **A campaign's own calendar:** yes (the owner, #5364). The design is
   [`calendars.md`](calendars.md). **Changed by the owner on 2026-12-05 (#5386):** with no
   calendar, "the 2nd day of summer" is no longer only words; it is ordered inside its summer
   (2.4a).
2. **A secret visit newer than the shown one:** the DM's card and screen show a second line,
   "Also, kept from the players: last known in Y (Day 12)". Players never see it, and it never
   changes what they see (rule 7).
3. **The next kinds of fact:** a death and a hand-over, once visits have been scored on the
   sample. Promises already carry due dates, so they come after.

**Who builds:** GraphEngineer builds slices 2 to 4; CloudDev-lead and WebDev-lead build slice 5.

## 9. What revision 2 changed (2026-12-05, #5386)

| Where | Before | Now |
|---|---|---|
| 2.2 | four columns for "happened" | `when_in` added: where a time sits inside a season or a moon |
| 2.4 | "the 2nd day of summer" stays as words with no calendar | read by 2.4a |
| 2.4a | (new) | the built-in words, "which one", when two are the same summer, what is ordered, the calendar's precedence, the DM's marks |
| 2.5 | happened, then learned | happened, then the same named time, then learned |
| 2.6 | five card wordings | one more, for a season or moon time; "(the day after)" in a list |
| 2.7 | a day, as learned, not known | also "a different summer" |
| 6, 7 | | `when_in`, the marks, slices 3a and 7 |

**Ruled (Supervisor, 2026-12-05, on PR #5387):**

1. **The two limits:** accepted. 30 game days for a season and 7 for the moon, constants in one
   place, with 📅 Change when as the DM's override.
2. **The moon:** the stricter choice. Two different phases are ordered only when the words, a mark
   or the clock tie them to one moon; the order inside one phase stays (2.4a).
3. **The marks:** their pure part (7a) starts now, beside 3a; the rest (7b) follows slice 4.
