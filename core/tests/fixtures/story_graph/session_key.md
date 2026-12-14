# Session answer key (sample campaign)

What the graph should hold after the sample session is read: [the session transcript](https://docs.google.com/document/d/1BtHZ4O75886WHOoTq0FCPst2hdg7YLnsaCiI-kNsv-E/edit?usp=sharing), about 4,100 words of play in 'Speaker: words' lines, read together with the [small sample lore](https://docs.google.com/document/d/1zbt7g3r6uFfiSYr3fl_gyaxARhwJPizauI0jmiEa2aw/edit?usp=sharing). The player characters and many other names are invented for testing; some towns and non-player characters come from a published adventure (names only, never its text). The players agreed to its use as a public example. The session is linked in the [README](README.md), not copied here. **The line numbers** are lines of the session's plain-text export (blank lines count).

**Test players and speakers** (made-up usernames):

| Speaker in the transcript | Player character | Username |
|---|---|---|
| Cerric | Cerric Vanya'elen | `player_ist` |
| Belleros | Belleros Stormgrace | `player_jac` |
| Okthandom | Okthandom Korran | `player_eri` |
| Claude | Claude Ambere | `player_owe` |
| DM | (no player character; voices Keegan and Jebidiah) | a DM account |

**Tiers:** `stated` the words are in the text · `inferred` only implied, offered to the DM and never extracted · `needs_context` only readable with the lore or the recap ('she' is Keegan) · `recap_only` only in the 'Previously' recap on line 1: background, never this session's event · `by_rule` made by a rule. **Must find: no** means a good find if present, not a miss if absent. **Current: no** is history: true earlier in the session, not at its end. **`was_in`** is a visit: there at some point (#4530); it never says which visit is the latest, so its current column is blank, and DMbot holding it as the latest visit or as history both count as found (Supervisor's ruling on #4523, 2026-12-07).

**Totals:** 30 entries, 39 connections (18 must-find), 6 events, 2 road lengths.

## Connections

| id | from | tie | to | tier | must find | current | line | note |
|---|---|---|---|---|---|---|---|---|
| s001 | Cerric Vanya'elen | owns | Glyph | stated | yes | yes | 330 | 'Glyph, my owl familiar' |
| s002 | Okthandom Korran | carries | Lantern of Greater Tracking | stated | yes | yes | 69 | 'my Lantern of Tracking' (also line 292); the lore calls it the Lantern of Greater Tracking |
| s003 | Okthandom Korran | sibling | Nyssara | stated | yes | yes | 487 | 'my sister' on line 439 and 454; the name only on line 487 ('her name is Nyssara'): the first mention needs the later name |
| s004 | Okthandom Korran | sibling | Vaelrith | stated | yes | yes | 481 | another player says the name (478); Okthandom: 'no that's my brother' |
| s005 | Garret Velryn | owns | Garret's old sled | stated | yes | yes | 21 | 'you can take Garret's old sled' |
| s006 | Garret Velryn | member | Explorer's League | stated | yes | yes | 168 | 'a member of the Explorers' League' (also 201: 'his stature in the Explorers' League') |
| s007 | Garret Velryn | works_for | Garret's clients | stated | no | yes | 78 | 'He was hired as a guide' by people Keegan never met |
| s008 | Garret Velryn | was_in | Kelvin's Cairn | needs_context | yes |  | 192 | 'Kelvin's Cairn to find Garret': the lore and the recap say he vanished leading an expedition up it |
| s009 | Garret Velryn | owns | Boy | inferred | yes | yes | 15 | 'if Boy made it back and they didn't - Boy wouldn't leave him'; the DM (204): 'Boy came back missing his dog and missing his dogsled'. The owner says Boy is Garret's dog; offer it to the DM, never extract it |
| s010 | Belleros Stormgrace | knows (friendly) | Boy | stated | yes | yes | 129 | 'I would like Boy to be my lead sled dog'; 'Come on, Boy!' |
| s011 | Jebidiah | works_in | The kennel | stated | yes | yes | 21 | 'Jebidiah down at the kennel' |
| s012 | The kennel | in | Targos | inferred | no | yes | 132 | the party is in Targos (171) and walks down the road to it |
| s013 | Jebidiah | knows (friendly) | Garret Velryn | stated | no | yes | 132 | 'Garret's done a lot for me' |
| s014 | Jebidiah | associate | Keegan Velryn | needs_context | yes | yes | 21 | 'he does owe me a favor': Jebidiah owes her a favor (she is 'she', named only in the recap) |
| s016 | Claude Ambere | knows (friendly) | Okthandom Korran | stated | yes | yes | 448 | offers his wineskin: 'ok we friend' |
| s017 | Cerric Vanya'elen | knows (friendly) | Okthandom Korran | stated | no | yes | 442 | 'What's wrong Oak' |
| s018 | Belleros Stormgrace | knows (wary) | Cerric Vanya'elen | stated | no | yes | 114 | 'that's very self-serving' |
| s019 | Clan Battlehammer | works_in | Dwarven Valley | inferred | no | yes | 207 | 'the dwarven city'; 'the dwarves of Clan Battlehammer' |
| s020 | The party | was_in | Targos | stated | no |  | 171 | 'you're in Targos, right?' (about 2 PM) |
| s021 | The party | was_in | Bryn Shander | stated | no |  | 283 | they pass it around 3 PM |
| s022 | The party | was_in | The windbreak shelter | stated | yes |  | 412 | where they shelter at the end |
| s023 | Keegan Velryn | spouse | Garret Velryn | recap_only | no | yes | 1 | only in the 'Previously' recap ('whose husband, Garret'): background, no session date |
| s024 | Cerric Vanya'elen | member | The party | by_rule | yes | yes | 0 | the four player characters play together (#3036) |
| s025 | Belleros Stormgrace | member | The party | by_rule | yes | yes | 0 | the four player characters play together (#3036) |
| s026 | Okthandom Korran | member | The party | by_rule | yes | yes | 0 | the four player characters play together (#3036) |
| s027 | Claude Ambere | member | The party | by_rule | yes | yes | 0 | the four player characters play together (#3036) |
| s028 | Cerric Vanya'elen | knows | Belleros Stormgrace | by_rule | no | yes | 0 | player characters who play together know each other (#3036); the feeling words above are read from the lines |
| s029 | Cerric Vanya'elen | knows | Okthandom Korran | by_rule | no | yes | 0 | player characters who play together know each other (#3036); the feeling words above are read from the lines |
| s030 | Cerric Vanya'elen | knows | Claude Ambere | by_rule | no | yes | 0 | player characters who play together know each other (#3036); the feeling words above are read from the lines |
| s031 | Belleros Stormgrace | knows | Okthandom Korran | by_rule | no | yes | 0 | player characters who play together know each other (#3036); the feeling words above are read from the lines |
| s032 | Belleros Stormgrace | knows | Claude Ambere | by_rule | no | yes | 0 | player characters who play together know each other (#3036); the feeling words above are read from the lines |
| s033 | Okthandom Korran | knows | Claude Ambere | by_rule | no | yes | 0 | player characters who play together know each other (#3036); the feeling words above are read from the lines |
| s034 | Garret Velryn | associate | Dwarven Valley | stated | no | yes | 204 | the DM: 'he certainly knows where the Dwarven Valley is' (#3545, step 11b) |
| s035 | Targos | route | Bryn Shander | stated | no | yes | 283 | the party's journey: 'You make it to Bryn Shander without any issues following the road' (#4255) |
| s036 | Targos | route | Easthaven | stated | no | yes | 192 | the DM's other way: 'take the dogsled five hours to Easthaven' (not travelled this session; #4255) |
| s037 | Easthaven | route | Good Mead | stated | no | yes | 183 | 'Those are the three connected towns to Easthaven' (#4255) |
| s038 | Easthaven | route | Bryn Shander | stated | no | yes | 183 | 'Those are the three connected towns to Easthaven' (#4255) |
| s039 | Easthaven | route | Caer-Konig | stated | no | yes | 183 | 'Those are the three connected towns to Easthaven' (#4255) |

## Events of this session

| id | what happened | who | lines |
|---|---|---|---|
| s01 | Keegan asks for sled dogs; Jebidiah lends two sleds and eight dogs (one is Garret's old sled) and she gives 50 gold | the party, Keegan Velryn, Jebidiah | 15-138 |
| s02 | The party leaves Targos about 2 PM and passes Bryn Shander by 3 PM | the party | 171-295 |
| s03 | Two barbarians with chardalyn weapons ambush the party on the road past Bryn Shander; Okthandom is sickened by the chardalyn maul | the party, two attackers | 295-363 |
| s04 | The party rests and the temperature drops; a blizzard with 30 mph winds comes in and they shelter behind a windbreak | the party | 384-436 |
| s05 | Okthandom speaks of his sister Nyssara and the curse on his family; Vaelrith is named | Okthandom, Cerric, Belleros, Claude | 439-490 |
| s06 | The Lantern turns green: a monstrosity is within 300 feet, and Belleros says a yeti is near | Okthandom, Belleros | 493-499 |

## Map context (travel facts, no store yet)

| from | to | fact | line |
|---|---|---|---|
| Targos | Kelvin's Cairn | twenty miles | 6 |
| Targos | Dwarven Valley | 2 hours to the branch toward Termalaine, then 5 hours: 7 hours by dogsled | 171 |

## Road lengths

How far a road is, as the session says it (#4255): a property of the road, never a tie. Scored as found (a road between the two places with that length: the same amount and unit, or the same words when they give none), missed, and extra (a length this list doesn't hold). A run that doesn't read the session doesn't score them. DMbot reads a length from the DM's words on a journey, and only from a line that names one of its two ends, so the second (a way the DM offers, not travelled this session) is expected to stay missed: it is listed so a later reader that keeps the DM's offered ways is scored too.

| from | to | length | line | note |
|---|---|---|---|---|
| Targos | Bryn Shander | 1 hour | 283 | 'It's only 1 hour to Bryn Shander' on the party's journey |
| Targos | Easthaven | five hours | 192 | 'take the dogsled five hours to Easthaven'; read only if that journey is walked |

## Entries

### People (11)

| name | also called | note |
|---|---|---|
| Cerric Vanya'elen | Cerric | Player character (speaker 'Cerric'). |
| Belleros Stormgrace | Belleros | Player character (speaker 'Belleros'). |
| Okthandom Korran | Okthandom, Oak | Player character (speaker 'Okthandom'); 'Oak' is a nickname. |
| Claude Ambere | Claude | Player character (speaker 'Claude'). |
| Keegan Velryn |  | Garret's wife. Never named in play, only 'she' and 'the lady': the name needs the recap or the lore. |
| Garret Velryn | Garret | Missing guide and explorer. |
| Jebidiah | Jebediah | Kennel master the DM voices. |
| Vaelrith |  | Okthandom's brother, named by Belleros and confirmed by Okthandom. |
| Nyssara |  | Okthandom's sister: 'my sister' first, her name 48 lines later. |
| The barbarian with the maul | barbarian with the maul, barbarian with a maul, maul barbarian, barbarian wielding a maul, maul-wielding barbarian | Unnamed. One of the two raiders who ambush the sleds (session line 330); kept as a person the story never names (owner, #3736, #3740), a good find, not a must; never as a name. |
| The barbarian with the morningstar | barbarian with the morningstar, barbarian with a morningstar, morningstar barbarian, barbarian wielding a morningstar, morningstar-wielding barbarian | Unnamed. One of the two raiders who ambush the sleds (session line 326); kept as a person the story never names (owner, #3736, #3740), a good find, not a must; never as a name. |

### Creatures (3)

| name | also called | note |
|---|---|---|
| Glyph |  | Cerric's owl familiar. |
| Boy |  | The lead sled dog. |
| Yeti |  | Named as a danger and as near the shelter at the end. |

### Groups (4)

| name | also called | note |
|---|---|---|
| The party | the party, the four of you, my friends | The four player characters. |
| Garret's clients |  | Unnamed. Hired Garret as a guide; Keegan never met them. |
| Explorer's League | the Explorers' League | Guild of explorers. |
| Clan Battlehammer |  | Dwarves Belleros wants to ask what happened. |

### Places (10)

| name | also called | note |
|---|---|---|
| Targos |  |  |
| Bryn Shander |  |  |
| Easthaven |  |  |
| Good Mead | Goodmead |  |
| Caer-Konig |  |  |
| Termalaine |  |  |
| Kelvin's Cairn |  |  |
| Dwarven Valley |  |  |
| The kennel |  | Where Jebidiah keeps the dogs, in Targos. |
| The windbreak shelter |  | Unnamed small shelter against a cliff where the party spends the blizzard. |

### Items (2)

| name | also called | note |
|---|---|---|
| Garret's old sled |  | The sled Keegan lets the party take. |
| Lantern of Greater Tracking | Lantern of Tracking | Okthandom's lantern; it turns green near a monstrosity. |

## Must not find

- line 1, the DM's long 'Previously...' speech, is the recap of the earlier session: none of its events (the Rime sacrifices, the wolf figurine sale, the ferry, the ice troll, Fizzlebomb overboard, the owlbears, Boy found, Keegan's plea) may be dated to this session or retold as this session's events; its ties are background only
- the two barbarians are 'the attackers' and nothing more: no entry named 'the morningstar barbarian' or 'the maul barbarian' (#3244 rule 3); since the owner's #3736 and #3740 rule each is kept as a person the story never names (the two unnamed entries, a good find, not a must), and no edge like 'hits' or 'swings at' for any blow, jab, fumble or frighten (single actions, rule 1); nothing is expected until slice 6 types a repeated fight
- a plan is not a fact: 'we go to Easthaven then circle back through the dwarven city', and 'the caravan from Easthaven will likely go to Goodmead, Bryn Shander or Caer-Konig' (a prediction, rule 5)
- any link made from dice rolls, hit points, saves, initiative, spell slots, Goodberry or other spells and rules talk
- only unique items are tracked (#3373): no entry or tie for the two sleds and eight dogs, rations, the spear, the heavy crossbow, the greatsword, the shortsword, the wineskin, the tarps and tents, the spellbook or the chardalyn weapons the attackers hold
- 'you elves all look alike to me' is a joke, not a relationship
- distances, speeds and times (the map context below) are travel facts, not ties between people
- 'she' and 'the lady' are never a new person: they are Keegan Velryn, and 'he' in Jebidiah's lines is Jebidiah

## Waits for a later slice

- Glyph travels with the party (travels_with, #3176)
- the road ambush as a deed ('attacked'), until session events have their own design note

## Story threads (quests slice 1, #4453; design #4450 §9.3)

Who gave it, who it is aimed at, and who takes it on when it is one character's own pursuit. The party is never named: a thread is the party's unless it has a taker. These replace the old "the party works for" rows. **Hint**: a question the text leaves open, counted when found and never missed.

| ID | Kind | Thread | Giver | Target | Takes it on | About (missing / in danger) | Must find | Line | Note |
|---|---|---|---|---|---|---|---|---|---|
| sq01 | quest | Find Garret Velryn | Keegan Velryn | Garret Velryn |  |  | yes | 135 | an ask and a taker; replaces s015; must-find since quests slice 5 (the session reader reads new threads, #4522) |
