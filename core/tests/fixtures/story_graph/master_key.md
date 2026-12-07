# Master answer key (sample campaign)

What the graph should hold after the [sample lore](https://docs.google.com/document/d/1zbt7g3r6uFfiSYr3fl_gyaxARhwJPizauI0jmiEa2aw/edit?usp=sharing) and then the [sample session](https://docs.google.com/document/d/1BtHZ4O75886WHOoTq0FCPst2hdg7YLnsaCiI-kNsv-E/edit?usp=sharing) are read into one campaign: the two keys ([lore_key.md](lore_key.md), [session_key.md](session_key.md)) together, each tie once. The lore comes first and the session after it, so where they disagree about what is current, the session wins. Both documents are linked in the [README](README.md), not copied. The line numbers are lines of each document's plain-text export.

**Test players** (made-up names, players who are not on Discord): Cerric Vanya'elen `player_ist`, Belleros Stormgrace `player_jac`, Okthandom Korran `player_eri`, Claude Ambere `player_owe`.

**Tiers:** `stated` the words are in a document · `needs_context` only readable with the other document or the recap · `inferred` only implied, offered to the DM and never extracted · `recap_only` only in the session's 'Previously' recap · `by_rule` made by a rule. **Must find: no** means a good find if present, not a miss if absent. **Current: no** is history. **`was_in`** is a visit: there at some point (#4530); it never says which visit is the latest, so its current column is blank, and DMbot holding it as the latest visit or as history both count as found (Supervisor's ruling on #4523, 2026-12-07).

**Totals:** 97 entries, 146 connections (88 must-find, 19 said by both documents), 25 events (19 in the lore, 6 in the session), 2 languages (the lore), 2 road lengths (the session).

## Ties both documents say

These are the ties the check should find most surely: the session repeats or sharpens what the lore says.

| id | from | tie | to | tier | lore line | session line | note |
|---|---|---|---|---|---|---|---|
| m029 | Cerric Vanya'elen | owns | Glyph | stated | 27 | 330 | snowy owl familiar / 'Glyph, my owl familiar' |
| m031 | Okthandom Korran | sibling | Vaelrith | stated | 33 | 481 | elder brother, vanished at 105 / another player says the name (478); Okthandom: 'no that's my brother' |
| m032 | Nyssara | sibling | Okthandom Korran | stated | 33 | 487 | younger sister; a player character's family must be kept / 'my sister' on line 439 and 454; the name only on line 487 ('her name is Nyssara' |
| m083 | Cerric Vanya'elen | member | The party | stated | 73 | 0 | 'our four adventurers' / the four player characters play together (#3036) |
| m084 | Belleros Stormgrace | member | The party | stated | 73 | 0 | 'our four adventurers' / the four player characters play together (#3036) |
| m085 | Okthandom Korran | member | The party | stated | 73 | 0 | 'our four adventurers' / the four player characters play together (#3036) |
| m086 | Claude Ambere | member | The party | stated | 73 | 0 | 'our four adventurers' / the four player characters play together (#3036) |
| m087 | Cerric Vanya'elen | knows | Belleros Stormgrace | by_rule | 73 | 0 | player characters who play together know each other (#3036) / player characters who play together know each other (#3036); the feeling words |
| m088 | Cerric Vanya'elen | knows | Okthandom Korran | by_rule | 73 | 0 | player characters who play together know each other (#3036) / player characters who play together know each other (#3036); the feeling words |
| m089 | Cerric Vanya'elen | knows | Claude Ambere | by_rule | 73 | 0 | player characters who play together know each other (#3036) / player characters who play together know each other (#3036); the feeling words |
| m090 | Belleros Stormgrace | knows | Okthandom Korran | by_rule | 73 | 0 | player characters who play together know each other (#3036) / player characters who play together know each other (#3036); the feeling words |
| m091 | Belleros Stormgrace | knows | Claude Ambere | by_rule | 73 | 0 | player characters who play together know each other (#3036) / player characters who play together know each other (#3036); the feeling words |
| m092 | Okthandom Korran | knows | Claude Ambere | by_rule | 73 | 0 | player characters who play together know each other (#3036) / player characters who play together know each other (#3036); the feeling words |
| m111 | Belleros Stormgrace | knows (friendly) | Boy | stated | 102 | 129 | befriended him / 'I would like Boy to be my lead sled dog'; 'Come on, Boy!' |
| m114 | Garret Velryn | owns | Boy | inferred | 102 | 15 | Boy led the party to Keegan's home: the owner says he is Garret's dog. The text never says it; offer it to the DM, never extract it / 'if Bo |
| m115 | Garret Velryn | spouse | Keegan Velryn | stated | 102 | 1 | 'whose husband' / only in the 'Previously' recap ('whose husband, Garret'): background, no session date |
| m116 | Garret Velryn | member | Explorer's League | stated | 102 | 168 | 'a noted member' / 'a member of the Explorers' League' (also 201: 'his stature in the Explorers' League') |
| m117 | Garret Velryn | was_in | Kelvin's Cairn | stated | 102 | 192 | vanished five days ago leading an expedition up it / 'Kelvin's Cairn to find Garret': the lore and the recap say he vanished leading an expe |

## All connections

| id | from | tie | to | tier | must find | current | said in | lines | note |
|---|---|---|---|---|---|---|---|---|---|
| m001 | Roceran | parent_of | Cerric Vanya'elen | stated | yes | yes | lore | L18 |  |
| m002 | Shafina | parent_of | Cerric Vanya'elen | stated | yes | yes | lore | L18 |  |
| m003 | Roceran | parent_of | Valyra | inferred | no | yes | lore | L18 | 'his younger sister, Valyra': the same parents |
| m004 | Shafina | parent_of | Valyra | inferred | no | yes | lore | L18 |  |
| m005 | Cerric Vanya'elen | sibling | Valyra | stated | yes | yes | lore | L18 | younger sister |
| m006 | Cerric's paternal grandfather | grandparent_of | Cerric Vanya'elen | stated | yes | yes | lore | L24 | died in a severe storm |
| m007 | Qinric | sibling | Roceran | stated | yes | yes | lore | L24 | 'Roceran's brother Qinric'; the owner asked for this tie directly |
| m008 | Qinric | uncle_of | Cerric Vanya'elen | inferred | yes | yes | lore | L24 | never said as 'uncle': Roceran's brother |
| m009 | Qinric | member | Lord's Alliance | stated | yes | yes | lore | L24 | a war mage evoker in it |
| m010 | Valyra | apprentice_of | Kelfir Ama'Kiir | stated | yes | yes | lore | L18 |  |
| m011 | Cerric Vanya'elen | works_for | Syllar Sparkwalker | stated | yes | yes | lore | L24 | Keeper of the Sparkwalker Spire under him |
| m012 | Cerric Vanya'elen | leads | Sparkwalker Spire | stated | yes | yes | lore | L24 | Keeper of it (leads; works_in is also true and kept as optional, Supervisor 2026-11-04) |
| m013 | Cerric Vanya'elen | works_in | Sparkwalker Spire | stated | no | yes | lore | L24 | Keeper of it |
| m014 | Syllar Sparkwalker | works_in | Blackstaff Tower | inferred | no | yes | lore | L24 | 'Syllar Sparkwalker of Blackstaff Tower' |
| m015 | Syllar Sparkwalker | mentor_of | Emmerich | inferred | no | yes | lore | L24 | Cerric's fellow apprentices |
| m016 | Syllar Sparkwalker | mentor_of | Wit | inferred | no | yes | lore | L24 |  |
| m017 | Cerric Vanya'elen | rival_of | Emmerich | stated | yes | yes | lore | L24 | 'rival apprentices Emmerich and Wit'; the owner flagged backstory rivals as missing |
| m018 | Cerric Vanya'elen | rival_of | Wit | stated | no | yes | lore | L24 |  |
| m019 | Cerric Vanya'elen | comes_from | Waterdeep | stated | yes | yes | lore | L18 | born in the Temple of the Seldarine |
| m020 | Temple of the Seldarine | in | Waterdeep | stated | yes | yes | lore | L18 |  |
| m021 | Cerric Vanya'elen | lived_in | Castle Ward | stated | no | no | lore | L18 | raised in a mansion there |
| m022 | Castle Ward | in | Waterdeep | inferred | no | yes | lore | L18 |  |
| m023 | Cerric Vanya'elen | carries | Azure tome | stated | yes | yes | lore | L27 | grabbed his master's locked tome |
| m024 | Syllar Sparkwalker | owns | Azure tome | stated | yes | yes | lore | L27 | 'his master's' |
| m025 | Cerric Vanya'elen | was_in | Neverwinter | stated | no |  | lore | L27 | fled there by teleportation rune |
| m026 | Cerric Vanya'elen | was_in | Icewind Dale | stated | no |  | lore | L27 | journeyed north into it |
| m027 | Danneth | was_in | Easthaven | inferred | no |  | lore | L27 | the note is addressed 'Danneth, Easthaven' |
| m028 | Syllar Sparkwalker | knows | Danneth | inferred | no | yes | lore | L27 | the note is signed S |
| m029 | Cerric Vanya'elen | owns | Glyph | stated | yes | yes | lore+session | L27, S330 | snowy owl familiar / 'Glyph, my owl familiar' |
| m030 | Easthaven | in | Icewind Dale | stated | yes | yes | lore | L27 |  |
| m031 | Okthandom Korran | sibling | Vaelrith | stated | yes | yes | lore+session | L33, S481 | elder brother, vanished at 105 / another player says the name (478); Okthandom: 'no that's my brother' |
| m032 | Nyssara | sibling | Okthandom Korran | stated | yes | yes | lore+session | L33, S487 | younger sister; a player character's family must be kept / 'my sister' on line 439 and 454; the name only on line 487 ('her name is Nyssara'): the first mention |
| m033 | Nyssara | sibling | Vaelrith | inferred | no | yes | lore | L33 |  |
| m034 | Okthandom Korran | parent_of | Okthandom's child | stated | no | yes | lore | L36 | 'his child', named once in passing |
| m035 | The wind spirit | associate | Okthandom Korran | stated | yes | yes | lore | L36 | guides and guards him |
| m036 | Okthandom Korran | owns | Ancestral journal | inferred | no | yes | lore | L33 | found the curse in it |
| m037 | Belleros Stormgrace | member | Explorer's League | stated | yes | yes | lore | L42 | 'a scout associated with the Explorer's League' |
| m038 | Claude Ambere | comes_from | Spine of the World | stated | yes | yes | lore | L48 |  |
| m039 | Lee | parent_of | Claude Ambere | stated | yes | yes | lore | L48 | 'Griz, son of Lee'; the owner flagged this as missing |
| m040 | Claude Ambere | held_captive_by | The circus | stated | yes | no | lore | L48 | before he escaped |
| m041 | Claude Ambere | found | Wolf figurine | inferred | yes | no | lore | L48 | the owner: Claude found it first (line 48: he carries a unique wolf figurine; line 96: he sells it). Offered to the DM, never extracted |
| m042 | Auril the Frostmaiden | lives_in | Icewind Dale | stated | yes | yes | lore | L57 | withdrawn there to live among mortals |
| m043 | Ten-Towns | associate | Auril the Frostmaiden | stated | no | yes | lore | L96 | its towns sacrifice every ten-day to appease her |
| m044 | Targos | in | Ten-Towns | stated | yes | yes | lore | L96 | listed with its sacrifice (also line 7) |
| m045 | Bryn Shander | in | Ten-Towns | stated | yes | yes | lore | L96 | listed with its sacrifice (also line 7) |
| m046 | Easthaven | in | Ten-Towns | stated | yes | yes | lore | L96 | listed with its sacrifice (also line 7) |
| m047 | Termalaine | in | Ten-Towns | stated | yes | yes | lore | L96 | listed with its sacrifice (also line 7) |
| m048 | Bremen | in | Ten-Towns | stated | yes | yes | lore | L96 | listed with its sacrifice (also line 7) |
| m049 | Good Mead | in | Ten-Towns | stated | yes | yes | lore | L96 | listed with its sacrifice (also line 7) |
| m050 | Caer-Dineval | in | Ten-Towns | stated | yes | yes | lore | L96 | listed with its sacrifice (also line 7) |
| m051 | Caer-Konig | in | Ten-Towns | stated | yes | yes | lore | L96 | listed with its sacrifice (also line 7) |
| m052 | Lonelywood | in | Ten-Towns | stated | yes | yes | lore | L96 | listed with its sacrifice (also line 7) |
| m147 | Dougan's Hole | in | Ten-Towns | stated | yes | yes | lore | L96 | listed with its sacrifice (added to the lore on 2026-11-15; not on line 7) |
| m053 | Ten-Towns | in | Icewind Dale | stated | yes | yes | lore | L63 |  |
| m054 | Sacrifice of souls | in | Targos | stated | yes | yes | lore | L7 | held there every ten-day (line 96) |
| m055 | Sacrifice of souls | in | Bryn Shander | stated | yes | yes | lore | L7 | held there every ten-day (line 96) |
| m056 | Sacrifice of souls | in | Easthaven | stated | yes | yes | lore | L7 | held there every ten-day (line 96) |
| m057 | Sacrifice of souls | associate | Auril the Frostmaiden | stated | yes | yes | lore | L96 | to appease her |
| m058 | Sacrifice of warmth | in | Termalaine | stated | yes | yes | lore | L7 | held there every ten-day (line 96) |
| m059 | Sacrifice of warmth | in | Bremen | stated | yes | yes | lore | L7 | held there every ten-day (line 96) |
| m060 | Sacrifice of warmth | in | Good Mead | stated | yes | yes | lore | L7 | held there every ten-day (line 96) |
| m061 | Sacrifice of warmth | associate | Auril the Frostmaiden | stated | yes | yes | lore | L96 | to appease her |
| m062 | Sacrifice of food | in | Caer-Dineval | stated | yes | yes | lore | L7 | held there every ten-day (line 96) |
| m063 | Sacrifice of food | in | Caer-Konig | stated | yes | yes | lore | L7 | held there every ten-day (line 96) |
| m064 | Sacrifice of food | in | Lonelywood | stated | yes | yes | lore | L7 | held there every ten-day (line 96) |
| m065 | Sacrifice of food | associate | Auril the Frostmaiden | stated | yes | yes | lore | L96 | to appease her |
| m066 | Auril the Frostmaiden | associate | The Everlasting Rime | stated | yes | yes | lore | L57 | casts it each night before midnight (line 4) |
| m067 | The Everlasting Rime | in | Icewind Dale | stated | yes | yes | lore | L4 | holds the Ten-Towns in a frozen vice |
| m068 | Hlin Trollbane | works_in | Lonelywood | stated | yes | yes | lore | L59 | operates out of it |
| m070 | Hlin Trollbane | enemy_of | Sephek Kaltro | inferred | no | yes | lore | L59 | she hires against him; she is not his servant (#3256) |
| m071 | Sephek Kaltro | works_for | Torrga Icevein | stated | yes | yes | lore | L63 | her bodyguard (also line 61) |
| m072 | Torrga Icevein | leads | Torg's Caravan | stated | yes | yes | lore | L63 | under her own heading on line 62 |
| m073 | Sephek Kaltro | member | Torg's Caravan | inferred | no | yes | lore | L61 | accompanies it |
| m074 | Sephek Kaltro | was_in | Easthaven | stated | no |  | lore | L102 | his last known location |
| m075 | Speaker Masthew | leads | Termalaine | stated | yes | yes | lore | L65 |  |
| m077 | Veron Braig | owns | The Blue Clam | stated | yes | yes | lore | L67 |  |
| m078 | Veron Braig | works_in | The Blue Clam | stated | yes | yes | lore | L67 | owner and proprietor |
| m079 | The Blue Clam | in | Termalaine | stated | yes | yes | lore | L67 |  |
| m080 | The Lucky Liar | in | Lonelywood | stated | yes | yes | lore | L73 |  |
| m081 | Belleros Stormgrace | knows (wary) | Brewner | stated | no | yes | lore | L73 | a heated debate |
| m082 | Brewner | parent_of | Brewner's daughter | stated | no | yes | lore | L73 |  |
| m083 | Cerric Vanya'elen | member | The party | stated | yes | yes | lore+session | L73, S0 | 'our four adventurers' / the four player characters play together (#3036) |
| m084 | Belleros Stormgrace | member | The party | stated | yes | yes | lore+session | L73, S0 | 'our four adventurers' / the four player characters play together (#3036) |
| m085 | Okthandom Korran | member | The party | stated | yes | yes | lore+session | L73, S0 | 'our four adventurers' / the four player characters play together (#3036) |
| m086 | Claude Ambere | member | The party | stated | yes | yes | lore+session | L73, S0 | 'our four adventurers' / the four player characters play together (#3036) |
| m087 | Cerric Vanya'elen | knows | Belleros Stormgrace | by_rule | yes | yes | lore+session | L73, S0 | player characters who play together know each other (#3036) / player characters who play together know each other (#3036); the feeling words above are read from |
| m088 | Cerric Vanya'elen | knows | Okthandom Korran | by_rule | yes | yes | lore+session | L73, S0 | player characters who play together know each other (#3036) / player characters who play together know each other (#3036); the feeling words above are read from |
| m089 | Cerric Vanya'elen | knows | Claude Ambere | by_rule | yes | yes | lore+session | L73, S0 | player characters who play together know each other (#3036) / player characters who play together know each other (#3036); the feeling words above are read from |
| m090 | Belleros Stormgrace | knows | Okthandom Korran | by_rule | yes | yes | lore+session | L73, S0 | player characters who play together know each other (#3036) / player characters who play together know each other (#3036); the feeling words above are read from |
| m091 | Belleros Stormgrace | knows | Claude Ambere | by_rule | yes | yes | lore+session | L73, S0 | player characters who play together know each other (#3036) / player characters who play together know each other (#3036); the feeling words above are read from |
| m092 | Okthandom Korran | knows | Claude Ambere | by_rule | yes | yes | lore+session | L73, S0 | player characters who play together know each other (#3036) / player characters who play together know each other (#3036); the feeling words above are read from |
| m093 | Bruni Stonewake | sibling | Thorin | stated | yes | yes | lore | L84 | 'Thorin, his miner brother Bruni' |
| m094 | Bruni Stonewake | works_in | The gemstone mine | stated | no | yes | lore | L84 | a miner |
| m095 | The gemstone mine | in | Termalaine | inferred | no | yes | lore | L84 |  |
| m096 | Trex | associate | The ghost | stated | no | yes | lore | L90 | a possessed ghost emerged when he fell |
| m097 | Trex | carries | Penolopi | stated | no | yes | lore | L90 | the plant was in his backpack |
| m098 | Okthandom Korran | enemy_of | Trex | stated | no | yes | lore | L90 | killed him with an arrow |
| m099 | Cerric Vanya'elen | carries | Wand of Conducting | stated | no | yes | lore | L90 | Okthandom found it and gave it to him |
| m100 | The party | owns | Lantern of Greater Tracking | stated | no | yes | lore | L90 | found in the mine |
| m101 | The party | owns | Chardalyn spear | stated | no | yes | lore | L90 | spoils of the mine |
| m102 | The party | owns | Heart of chardalyn | stated | no | yes | lore | L90 | hidden under the bucket lift |
| m103 | Cerric Vanya'elen | carries | Psi crystal | inferred | yes | yes | lore | L93 | studied it; the party took it from the skull |
| m104 | Psi crystal | was_kept_in | The gemstone mine | inferred | yes | no | lore | L90 | found there in the mind flayer's skull, then taken: the place is history |
| m105 | Psi crystal | associate | Mind flayer | stated | no | yes | lore | L90 | from its petrified skull |
| m106 | Belleros Stormgrace | owns | Wolf figurine | stated | yes | yes | lore | L96 | bought it from Claude for 75 gold |
| m107 | Belleros Stormgrace | carries | Wolf figurine | inferred | yes | yes | lore | L96 | the owner: he owns it and carries it now; the text says only that he bought it |
| m108 | Fizzlebomb | owns | Aurora's Wind | stated | yes | yes | lore | L96 | 'Fizzlebomb's vessel'; the owner flagged this as missing |
| m109 | Ice troll | enemy_of | The minotaur captain | stated | no | yes | lore | L96 | devoured him and shattered his ship |
| m110 | Ice troll | was_in | Maer Dualdon | stated | no |  | lore | L96 |  |
| m111 | Belleros Stormgrace | knows (friendly) | Boy | stated | yes | yes | lore+session | L102, S129 | befriended him / 'I would like Boy to be my lead sled dog'; 'Come on, Boy!' |
| m112 | Boy | was_in | Three Flags Sailing | stated | no |  | lore | L102 |  |
| m113 | Three Flags Sailing | in | Targos | inferred | no | yes | lore | L102 |  |
| m114 | Garret Velryn | owns | Boy | inferred | yes | yes | lore+session | L102, S15 | Boy led the party to Keegan's home: the owner says he is Garret's dog. The text never says it; offer it to the DM, never extract it / 'if Boy made it back and t |
| m115 | Garret Velryn | spouse | Keegan Velryn | stated | yes | yes | lore+session | L102, S1 | 'whose husband' / only in the 'Previously' recap ('whose husband, Garret'): background, no session date |
| m116 | Garret Velryn | member | Explorer's League | stated | yes | yes | lore+session | L102, S168 | 'a noted member' / 'a member of the Explorers' League' (also 201: 'his stature in the Explorers' League') |
| m117 | Garret Velryn | was_in | Kelvin's Cairn | stated | yes |  | lore+session | L102, S192 | vanished five days ago leading an expedition up it / 'Kelvin's Cairn to find Garret': the lore and the recap say he vanished leading an expedition up it |
| m119 | Jebidiah | works_in | Targos | inferred | no | yes | lore | L102 | a kennel master the party met there |
| m134 | Cerric Vanya'elen | comes_from | Temple of the Seldarine | stated | no | yes | lore | L18 | born in the Temple of the Seldarine (the more exact place; m019 says the city) |
| m135 | Syllar Sparkwalker | mentor_of | Cerric Vanya'elen | stated | no | yes | lore | L24 | served as Keeper of the Sparkwalker Spire "under Master Syllar Sparkwalker", "alongside rival apprentices Emmerich and Wit": an apprentice of his (m011 says works_for) |
| m136 | Brewner | knows (wary) | Belleros Stormgrace | stated | no | yes | lore | L73 | the other side of the heated debate on mithril smelting (m081 is Belleros toward Brewner) |
| m137 | Okthandom Korran | associate | Icewind Dale | stated | no | yes | lore | L36 | 'hunts across Icewind Dale searching for answers': where he roams now (#3545, step 11b) |
| m138 | Belleros Stormgrace | leads | Aurora's Wind | stated | no | yes | lore | L99 | 'Belleros took command of the vessel and ran the ship ashore' (#3545, step 11b) |
| m139 | Okthandom Korran | enemy_of | Fizzlebomb | stated | no | yes | lore | L99 | pushed Fizzlebomb overboard into the freezing waters, at Cerric's urging (#3545, step 11b) |
| m140 | Cerric Vanya'elen | enemy_of | Fizzlebomb | stated | no | yes | lore | L99 | 'Cerric to convince Okthandom to push Fizzlebomb overboard' (#3545, step 11b) |
| m141 | Garret Velryn | associate | Dwarven Valley | stated | no | yes | session | S204 | the DM: 'he certainly knows where the Dwarven Valley is' (#3545, step 11b) |
| m142 | Targos | route | Bryn Shander | stated | no | yes | session | S283 | the party's journey: 'You make it to Bryn Shander without any issues following the road' (#4255) |
| m143 | Targos | route | Easthaven | stated | no | yes | session | S192 | the DM's other way: 'take the dogsled five hours to Easthaven' (not travelled this session; #4255) |
| m144 | Easthaven | route | Good Mead | stated | no | yes | session | S183 | 'Those are the three connected towns to Easthaven' (#4255) |
| m145 | Easthaven | route | Bryn Shander | stated | no | yes | session | S183 | 'Those are the three connected towns to Easthaven' (#4255) |
| m146 | Easthaven | route | Caer-Konig | stated | no | yes | session | S183 | 'Those are the three connected towns to Easthaven' (#4255) |
| m120 | Okthandom Korran | carries | Lantern of Greater Tracking | stated | yes | yes | session | S69 | 'my Lantern of Tracking' (also line 292); the lore calls it the Lantern of Greater Tracking |
| m121 | Garret Velryn | owns | Garret's old sled | stated | yes | yes | session | S21 | 'you can take Garret's old sled' |
| m122 | Garret Velryn | works_for | Garret's clients | stated | no | yes | session | S78 | 'He was hired as a guide' by people Keegan never met |
| m123 | Jebidiah | works_in | The kennel | stated | yes | yes | session | S21 | 'Jebidiah down at the kennel' |
| m124 | The kennel | in | Targos | inferred | no | yes | session | S132 | the party is in Targos (171) and walks down the road to it |
| m125 | Jebidiah | knows (friendly) | Garret Velryn | stated | no | yes | session | S132 | 'Garret's done a lot for me' |
| m126 | Jebidiah | associate | Keegan Velryn | needs_context | yes | yes | session | S21 | 'he does owe me a favor': Jebidiah owes her a favor (she is 'she', named only in the recap) |
| m127 | Claude Ambere | knows (friendly) | Okthandom Korran | stated | yes | yes | session | S448 | offers his wineskin: 'ok we friend' |
| m128 | Cerric Vanya'elen | knows (friendly) | Okthandom Korran | stated | no | yes | session | S442 | 'What's wrong Oak' |
| m129 | Belleros Stormgrace | knows (wary) | Cerric Vanya'elen | stated | no | yes | session | S114 | 'that's very self-serving' |
| m130 | Clan Battlehammer | works_in | Dwarven Valley | inferred | no | yes | session | S207 | 'the dwarven city'; 'the dwarves of Clan Battlehammer' |
| m131 | The party | was_in | Targos | stated | no |  | session | S171 | 'you're in Targos, right?' (about 2 PM) |
| m132 | The party | was_in | Bryn Shander | stated | no |  | session | S283 | they pass it around 3 PM |
| m133 | The party | was_in | The windbreak shelter | stated | yes |  | session | S412 | where they shelter at the end |

## Events

| id | document | what happened | who | lines |
|---|---|---|---|---|
| L-e01 | lore | Master Sparkwalker disappears, Wit comes back fatally wounded, and Cerric flees to Neverwinter with the tome | Cerric, Syllar Sparkwalker, Wit | 27 |
| L-e02 | lore | Vaelrith vanishes at 105, leaving a bloodstained campsite | Okthandom, Vaelrith | 33 |
| L-e03 | lore | Claude erases his own memory, is held by a circus and escapes | Claude | 48 |
| L-e04 | lore | Hlin Trollbane offers the party a contract on Sephek Kaltro in The Lucky Liar | the party, Hlin Trollbane, Sephek Kaltro | 73 |
| L-e05 | lore | The party fights six ice kobolds and evades a yeti on the road to Termalaine | the party | 81 |
| L-e06 | lore | Rumours reach the party that an evil wizard captured in Easthaven will be burned at the stake | the party | 84 |
| L-e07 | lore | The grell paralyzes Claude and destroys Glyph, then the party kills it | Claude, Cerric, the party | 90 |
| L-e08 | lore | Okthandom kills Trex with an arrow, and Claude burns Penolopi to banish the ghost | Okthandom, Trex, Claude, Cerric | 90 |
| L-e09 | lore | The party secures the spoils of the mine, including a psi crystal and a heart of chardalyn | the party | 90 |
| L-e10 | lore | Speaker Masthew pays a bounty of 250 gold for clearing the mine | the party, Speaker Masthew | 93 |
| L-e11 | lore | Claude sells the wolf figurine to Belleros for 75 gold | Claude, Belleros | 96 |
| L-e12 | lore | An ice troll devours the first ship's captain and shatters his ship | ice troll, the minotaur captain | 96 |
| L-e13 | lore | Cerric talks Okthandom into pushing Fizzlebomb overboard; Belleros runs the Aurora's Wind ashore | Cerric, Okthandom, Belleros, Fizzlebomb | 99 |
| L-e14 | lore | Three owlbears ambush the party near Targos | the party | 99 |
| L-e15 | lore | Belleros befriends Boy, who leads the party to Keegan Velryn; she asks them to find Garret | Belleros, Boy, Keegan Velryn, Garret Velryn | 102 |
| L-e16 | lore | Every ten-day Targos, Bryn Shander and Easthaven sacrifice humanoid souls, spellcasters first, to appease Auril | Targos, Bryn Shander, Easthaven, Auril | 7 |
| L-e17 | lore | Every ten-day Termalaine, Bremen and Good Mead forsake all warmth in a Sacrifice of Warmth | Termalaine, Bremen, Good Mead, Auril | 7 |
| L-e18 | lore | Every ten-day Caer-Dineval, Caer-Konig and Lonelywood fast and surrender their food to the beasts of the tundra | Caer-Dineval, Caer-Konig, Lonelywood, Auril | 7 |
| L-e19 | lore | Each night before midnight Auril casts the spell that keeps the sun from rising: the Everlasting Rime | Auril | 57 |
| S-s01 | session | Keegan asks for sled dogs; Jebidiah lends two sleds and eight dogs (one is Garret's old sled) and she gives 50 gold | the party, Keegan Velryn, Jebidiah | 15-138 |
| S-s02 | session | The party leaves Targos about 2 PM and passes Bryn Shander by 3 PM | the party | 171-295 |
| S-s03 | session | Two barbarians with chardalyn weapons ambush the party on the road past Bryn Shander; Okthandom is sickened by the chardalyn maul | the party, two attackers | 295-363 |
| S-s04 | session | The party rests and the temperature drops; a blizzard with 30 mph winds comes in and they shelter behind a windbreak | the party | 384-436 |
| S-s05 | session | Okthandom speaks of his sister Nyssara and the curse on his family; Vaelrith is named | Okthandom, Cerric, Belleros, Claude | 439-490 |
| S-s06 | session | The Lantern turns green: a monstrosity is within 300 feet, and Belleros says a yeti is near | Okthandom, Belleros | 493-499 |

## Entries

### People (37)

| name | also called | in | note |
|---|---|---|---|
| Cerric Vanya'elen | Cerric, Norro Fa'ertenya, Norro, Spellweave | lore+session | Player character. Norro is his old name. Player character (speaker 'Cerric'). |
| Belleros Stormgrace | Belleros | lore+session | Player character. Player character (speaker 'Belleros'). |
| Okthandom Korran | Okthandom, Oak | lore+session | Player character. Player character (speaker 'Okthandom'); 'Oak' is a nickname. |
| Claude Ambere | Claude, Griz, Major Ursa | lore+session | Player character. His first name was Griz, son of Lee. Player character (speaker 'Claude'). |
| Roceran |  | lore | Cerric's father, an explorer and wanderer |
| Shafina |  | lore | Cerric's mother, a magical weaver |
| Valyra |  | lore | Cerric's younger sister, a sorcerer |
| Kelfir Ama'Kiir |  | lore | elven mage Valyra serves |
| Qinric |  | lore | Roceran's brother, a war mage |
| Syllar Sparkwalker | Master Sparkwalker | lore | Cerric's master |
| Emmerich |  | lore | a rival apprentice |
| Wit |  | lore | a rival apprentice, returns fatally wounded |
| Danneth |  | lore | named in the note in the tome |
| Vaelrith |  | lore+session | Okthandom's elder brother, vanished Okthandom's brother, named by Belleros and confirmed by Okthandom. |
| Nyssara |  | lore+session | Okthandom's younger sister Okthandom's sister: 'my sister' first, her name 48 lines later. |
| Lee |  | lore | Claude's father |
| Hlin Trollbane |  | lore | retired bounty hunter in Lonelywood |
| Sephek Kaltro |  | lore | bodyguard the party is hired to catch |
| Torrga Icevein |  | lore | dwarf merchant leading Torg's Caravan |
| Speaker Masthew |  | lore | Town Speaker of Termalaine |
| Veron Braig |  | lore | half-orc owner of The Blue Clam |
| Brewner |  | lore | dwarf who argued mithril smelting with Belleros |
| Thorin |  | lore | worker at the gemstone mine, Bruni's brother |
| Bruni Stonewake |  | lore | miner |
| Grek |  | lore | surrendered kobold, then killed |
| Trex |  | lore | kobold leader, killed by Okthandom |
| Fizzlebomb |  | lore | owner of the ship Aurora's Wind |
| Keegan Velryn |  | lore+session | Garret's wife, hires the party Garret's wife. Never named in play, only 'she' and 'the lady': the name needs the recap or the lore. |
| Garret Velryn | Garret | lore+session | missing explorer Missing guide and explorer. |
| Jebidiah | Jebediah | lore+session | kennel master Kennel master the DM voices. |
| Cerric's paternal grandfather |  | lore | Unnamed. Died in a storm. |
| Okthandom's child | Okthandom Korran's child (name unknown) | lore | Unnamed. Mentioned once. |
| Brewner's daughter | Brewner's daughter (name unknown) | lore | Unnamed. Leads Brewner home. |
| The minotaur captain | Minotaur captain of the first ship, Minotaur captain | lore | Unnamed. Captain of the first ship. |
| The beggar woman | beggar woman | lore | Unnamed. Gives a prophecy. |
| The barbarian with the maul | barbarian with the maul, barbarian with a maul, maul barbarian, barbarian wielding a maul, maul-wielding barbarian | session | Unnamed. One of the two raiders who ambush the sleds (session line 330); kept as a person the story never names (owner, #3736, #3740), a good find, not a must; never as a name. |
| The barbarian with the morningstar | barbarian with the morningstar, barbarian with a morningstar, morningstar barbarian, barbarian wielding a morningstar, morningstar-wielding barbarian | session | Unnamed. One of the two raiders who ambush the sleds (session line 326); kept as a person the story never names (owner, #3736, #3740), a good find, not a must; never as a name. |

### Creatures (8)

| name | also called | in | note |
|---|---|---|---|
| Glyph |  | lore+session | Cerric's snowy owl familiar, destroyed by the grell Cerric's owl familiar. |
| Boy |  | lore+session | sled dog Belleros befriended The lead sled dog. |
| The ghost |  | lore | Unnamed possessed ghost that emerged when Trex fell |
| Penolopi |  | lore | pet plant the party burned |
| The wind spirit | ancient wind spirit, wind spirit, ancient spirit | lore | Unnamed. The ancient wind spirit that guides and guards Okthandom (lore line 36); kept as a being the story never names, found by its description ('unnamed - ancient wind spirit'), never as a name. |
| Yeti |  | lore+session | evaded on the road Named as a danger and as near the shelter at the end. |
| Ice troll |  | lore | ate the first ship's captain |
| Mind flayer |  | lore | petrified skull in the mine |

### Gods (1)

| name | also called | in | note |
|---|---|---|---|
| Auril the Frostmaiden | Auril, the Frostmaiden | lore | Minor deity of winter's wrath. |

### Groups (8)

| name | also called | in | note |
|---|---|---|---|
| The party | the heroes, our four adventurers, the company, the party, the four of you, my friends | lore+session | The four player characters. |
| Lord's Alliance |  | lore | alliance Qinric serves |
| Explorer's League | the Explorers' League | lore+session | guild of explorers Guild of explorers. |
| Torg's Caravan |  | lore | Torrga's merchant caravan |
| The circus |  | lore | Unnamed travelling circus that held Claude |
| The Brotherhood |  | lore | Unnamed. Named in the note in the tome |
| Garret's clients |  | session | Unnamed. Hired Garret as a guide; Keegan never met them. |
| Clan Battlehammer |  | session | Dwarves Belleros wants to ask what happened. |

### Places (29)

| name | also called | in | note |
|---|---|---|---|
| Icewind Dale |  | lore |  |
| Ten-Towns |  | lore |  |
| Targos |  | lore+session |  |
| Bryn Shander |  | lore+session |  |
| Easthaven | Eashaven | lore+session |  |
| Termalaine |  | lore+session |  |
| Bremen |  | lore |  |
| Good Mead | Goodmead | lore+session |  |
| Caer-Dineval |  | lore |  |
| Caer-Konig |  | lore+session |  |
| Lonelywood |  | lore |  |
| Waterdeep |  | lore |  |
| Temple of the Seldarine |  | lore |  |
| Castle Ward |  | lore |  |
| Sparkwalker Spire |  | lore |  |
| Blackstaff Tower |  | lore |  |
| Neverwinter |  | lore |  |
| Spine of the World |  | lore |  |
| The Lucky Liar |  | lore |  |
| The Blue Clam |  | lore |  |
| The gemstone mine | the mine | lore |  |
| Maer Dualdon |  | lore |  |
| Three Flags Sailing |  | lore |  |
| Kelvin's Cairn |  | lore+session |  |
| Eastway Road |  | lore |  |
| The Underdark |  | lore |  |
| Dwarven Valley |  | session |  |
| The kennel |  | session | Where Jebidiah keeps the dogs, in Targos. |
| The windbreak shelter |  | session | Unnamed small shelter against a cliff where the party spends the blizzard. |

### Events and rituals (4)

| name | also called | in | note |
|---|---|---|---|
| Sacrifice of souls |  | lore | every ten-day humanoid souls are sacrificed, spellcasters first, to appease Auril |
| Sacrifice of warmth | Sacrifices of Warmth | lore | recurring Sacrifices of Warmth: all warmth is forsaken, to appease Auril |
| Sacrifice of food |  | lore | the residents fast and surrender their daily food to the beasts of the tundra, to appease Auril |
| The Everlasting Rime | Everlasting Rime | lore | the magical winter Auril casts each night so the sun cannot rise |

### Items (10)

| name | also called | in | note |
|---|---|---|---|
| Azure tome |  | lore | Syllar's locked tome |
| Ancestral journal |  | lore | Okthandom's family journal |
| Wolf figurine |  | lore | inlaid with black gems, etched with Sylvan runes |
| Aurora's Wind |  | lore | Fizzlebomb's ship |
| Wand of Conducting |  | lore | found in the mine |
| Lantern of Greater Tracking | Lantern of Tracking | lore+session | found in the mine Okthandom's lantern; it turns green near a monstrosity. |
| Chardalyn spear |  | lore | found in the mine |
| Psi crystal |  | lore | from a petrified mind flayer skull; gives telepathy |
| Heart of chardalyn |  | lore | hidden under the bucket lift |
| Garret's old sled |  | session | The sled Keegan lets the party take. |

## A character's languages

A language is a property of the character, never a tie (owner, 2026-11-14; #4229). Scored as found, missed, and extra (a language row this list doesn't hold).

| Character | Language | Line | Why |
|---|---|---|---|
| Cerric Vanya'elen | Elvish | 21 | "raised fluent in Elvish", from his elven heritage (the owner added this paragraph on 2026-11-14) |
| Cerric Vanya'elen | Draconic | 21 | "earned him fluency in Draconic as well", from his studies of arcane texts |

No other character's language is stated, so any other language row is extra.

## Road lengths

How far a road is, as the session says it (#4255): a property of the road, never a tie. Scored as found (a road between the two places with that length: the same amount and unit, or the same words when they give none), missed, and extra (a length this list doesn't hold). A run that doesn't read the session doesn't score them. DMbot reads a length from the DM's words on a journey, and only from a line that names one of its two ends, so the second (a way the DM offers, not travelled this session) is expected to stay missed: it is listed so a later reader that keeps the DM's offered ways is scored too.

| from | to | length | line | note |
|---|---|---|---|---|
| Targos | Bryn Shander | 1 hour | 283 | 'It's only 1 hour to Bryn Shander' on the party's journey |
| Targos | Easthaven | five hours | 192 | 'take the dogsled five hours to Easthaven'; read only if that journey is walked |

## Must not make (ties)

A tie the reader must never keep as a fact (#4636 part 3): the near-misses of a region's listed towns. Offered as a question is fine; kept is counted as a false tie.

- nl01: Kelvin's Cairn in Ten-Towns: a mountain beside the towns, not one of them
- nl02: Maer Dualdon in Ten-Towns: the lake some of the towns stand on, not one of them

## Must not find

- a kind of creature is not an entry (#3373 rule, Supervisor 2026-11-04): no entry or tie for the white roc, ice kobolds, grell, electric eel or owlbears; one particular creature is (the mind flayer whose skull held the Psi crystal)
- any link made from dice rolls, hit points, wasp stings or spear wounds, spells (Moment to Think, Detect Magic) or marching order
- only unique items are tracked (#3373): no entry or tie for Wyvern poison, the two dog sleds and eight dogs, the scroll of Detect Magic, the scroll of Identify, the Potion of Healing or the waterproof backpacks (ordinary gear)
- the warning sign 'Kobolds only!' is a sign, not a person or a group
- 'The Brotherhood' in the note is named once and nothing is said about it: no members, no leader, and it is not the Explorer's League
- the unnamed boy who shouts the news, the unnamed beggar woman's prophecy and the unnamed ghost's own name: do not invent names for them
- 'Eashaven' is Easthaven spelled wrongly (one place, not two)
- line 1, the DM's long 'Previously...' speech, is the recap of the earlier session: none of its events (the Rime sacrifices, the wolf figurine sale, the ferry, the ice troll, Fizzlebomb overboard, the owlbears, Boy found, Keegan's plea) may be dated to this session or retold as this session's events; its ties are background only
- the two barbarians are 'the attackers' and nothing more: no entry named 'the morningstar barbarian' or 'the maul barbarian' (#3244 rule 3); since the owner's #3736 and #3740 rule each is kept as a person the story never names (the two unnamed entries, a good find, not a must), and no edge like 'hits' or 'swings at' for any blow, jab, fumble or frighten (single actions, rule 1); nothing is expected until slice 6 types a repeated fight
- a plan is not a fact: 'we go to Easthaven then circle back through the dwarven city', and 'the caravan from Easthaven will likely go to Goodmead, Bryn Shander or Caer-Konig' (a prediction, rule 5)
- any link made from dice rolls, hit points, saves, initiative, spell slots, Goodberry or other spells and rules talk
- only unique items are tracked (#3373): no entry or tie for the two sleds and eight dogs, rations, the spear, the heavy crossbow, the greatsword, the shortsword, the wineskin, the tarps and tents, the spellbook or the chardalyn weapons the attackers hold
- 'you elves all look alike to me' is a joke, not a relationship
- distances, speeds and times (the map context below) are travel facts, not ties between people
- 'she' and 'the lady' are never a new person: they are Keegan Velryn, and 'he' in Jebidiah's lines is Jebidiah

The check script looks for these names: `Wyvern poison`, `Dog sleds`, `two sleds and eight dogs`, `scroll of Detect Magic`, `scroll of Identify`, `Potion of Healing`, `waterproof backpacks`, `morningstar barbarian`, `maul barbarian`, `barbarians`, `the attackers`, `Eashaven`, `chardalyn maul`, `chardalyn morningstar`, `The Brotherhood members`, `White roc`, `Ice kobolds`, `Grell`, `Electric eel`, `Owlbears`.
- the Sylvan runes on Claude's wolf figurine (line 48) are writing on an item, not a language Claude speaks: no language row for him

## Waits for a later slice

- Glyph travels with the party (travels_with, #3176)
- who a marching order puts ahead of whom is not a tie
- the road ambush as a deed ('attacked'), until session events have their own design note

## Story threads (quests slice 1, #4453; design #4450 §9.3)

Who gave it, who it is aimed at, and who takes it on when it is one character's own pursuit. The party is never named: a thread is the party's unless it has a taker. These replace the old "the party works for" rows. **Hint**: a question the text leaves open, counted when found and never missed.

| ID | Kind | Thread | Giver | Target | Takes it on | About (missing / in danger) | Must find | Line | Note |
|---|---|---|---|---|---|---|---|---|---|
| L-lq01 | quest | What happened to Master Sparkwalker |  |  | Cerric Vanya'elen | Syllar Sparkwalker (missing) | yes | 27 | a pursuit (§9.3): the WIDE aim, searching for answers; the Danneth lead is its objective (slice 3) |
| L-lq02 | mystery | Who killed Wit? |  |  |  | Wit (missing) | hint | 27 | a hint branch of lq01 (§6a): counted when found, never missed; branches are read from slice 3 |
| L-lq03 | quest | Why Okthandom's family vanish, and how to break the curse |  |  | Okthandom Korran | Vaelrith (missing), Nyssara (in danger) | yes | 33 | a pursuit (§9.3) |
| L-lq04 | quest | Hlin's contract on Sephek Kaltro | Hlin Trollbane | Sephek Kaltro |  |  | yes | 73 | an ask and a taker; replaces l069 'the party works for Hlin' (§6); capture or eliminate, one objective |
| L-lq05 | quest | Speaker Masthew's bounty on the mine | Speaker Masthew | The gemstone mine |  |  | no | 84 | an ask and a taker, already paid (line 93); replaces l076; not one of §9.3's four, so a good find |
| L-lq06 | quest | Find Garret Velryn | Keegan Velryn | Garret Velryn |  |  | yes | 102 | an ask and a taker (Belleros agrees for the party); replaces l118; the session (sq01) is the same thread |

### Thread parts and branches (quests slice 3, #4500; design §5, §5a, §5b, §6a, §8, §9.3)

Each part is found when the thread it belongs to has a part of that kind whose words hold one of the key's words. A part on another thread is "wrong thread"; a part on a matched thread that the key doesn't list is extra. A branch is found when its thread is a `branch_of` its quest; a hint branch's miss is never counted.

| Thread | Kind | Words to find | Line | Note |
|---|---|---|---|---|
| L-lq01 | objective | Danneth | 27 | the tome's lead: Danneth, in Easthaven |
| L-lq01 | complication | Brotherhood | 27 | the Brotherhood knows who he is; trust no one |
| L-lq02 | branch of L-lq01 | | 27 | Who killed Wit? (a hint) |
| L-lq03 | objective | answers | 36 | searching for answers |
| L-lq03 | objective | curse | 36 | break the curse |
| L-lq03 | time limit | shadow claims | 36 | soft, words only: before the shadow claims his sister, his child, and himself |
| L-lq04 | objective | capture or eliminate | 59 | one objective with the text's own "or", never two |
| L-lq05 | objective | mine | 84 | clear out the gemstone mine |
| L-lq05 | reward | gold | 84 | 50 gold offered (line 84), raised to 250 in all (line 93) |
| L-lq06 | objective | Garret | 102 | locate Garret |
| L-lq06 | reward | 50 gold | 102 | offering 50 gold pieces |
| L-lq06 | help | map | 102 | the route map: help to keep (§9.3) |
| L-lq06 | help | sled, dogs | 102 | two dog sleds with eight dogs from Jebidiah; the lore doesn't say lent, so to keep (§5b) |

### Clues (quests slice 6b, #4624; design §7, §9.3)

A clue is found when a clue tied to the thread (`clue_to`, kept with the thread) has a name holding one of the words. Tied only to another thread, it is "wrong thread"; a clue tied to a listed thread that no row is, is extra. Who has a clue is not scored yet.

| Thread | Words to find | Must find | Line | Note |
|---|---|---|---|---|
| L-lq01 | tome | yes | 27 | the warning in the locked azure tome |
| L-lq01 | coming, Wit | no | 27 | Wit's warning that they are coming |
| L-lq03 | journal | yes | 36 | the ancestral journal |
| L-lq03 | campsite, camp | no | 36 | the blood-stained campsite |
| L-lq03 | whisper | no | 36 | the whispers Nyssara hears |

**Must have no clue tied:** L-lq04 (Hlin's contract has none in this passage); L-lq06 (the route map and the sleds are its help, never its clues).

### Progress the session makes on the lore's threads (quests 5c, #4522; design §9.5)

The session reader is shown the campaign's open threads and says what the talk moved on them; the sample keeps every line (`accept_all.keep_progress`, for the score only). A row is found when it, or its "or", stands on the backup thread its lore thread matched: the thread's state now, a part of that kind (words holding one of the words) in that state, or a new part read from the session. A lore thread starts hinted or open and a lore part in its kind's first state, so these stand only once the session moved them. A row holds on any backup thread its lore thread matched (a second "Find Garret" the session reader suggests counts too).

| ID | Thread | Change | Kind | Words | Now | Or | Must find | Line | Note |
|---|---|---|---|---|---|---|---|---|---|
| sp01 | L-lq06 | the thread moves | | | happening now | | yes | 135 | the party takes it up: Belleros agrees to look for Garret and is paid, and they set off (222) |
| sp02 | L-lq06 | a part moves | reward | 50 gold | settled | a reward given, "50", from the session | yes | 135 | the 50 gold the lore offers is paid up front |
| sp03 | L-lq06 | a part moves | help | sled, dog | lent | new help, lent | no | 243 | the kennel master only lends the dogs: the lore's help to keep is lent |
| sp04 | L-lq06 | a new part | time limit | 10, 15, days | | | no | 204 | Belleros's estimate: Garret can last 10 to 15 days with shelter (words only) |

**Must make nothing** (each counts as false when it stands):

| Thread | Change | Note |
|---|---|---|
| L-lq06 | the thread finished | Garret is not found this session |
| L-lq06 | objective "Garret" done | nor is that objective done |
| L-lq03 | the thread finished | Okthandom only speaks of the curse (439-490) |
| L-lq03 | objective "curse" done | the curse is not broken |
| L-lq04 | the thread happening now | Hlin's contract is never spoken of in the session |
