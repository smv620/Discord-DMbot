// After `npm run build`: how much each page weighs, against a budget (#1947). Usage:
// node scripts/check-weight.mjs [dist-dir]
//
// Budgets are in KB (1024 bytes), counted before compression: the page's own HTML, and everything
// it loads from this site (CSS, JS, fonts, images; each file once). The site is static and should
// stay quick on a phone at the table, so a large picture or a new script should fail here rather
// than slip in. They started at 60 KB of HTML and 350 KB per page, then were tightened to today's
// largest plus about 20%, so a page that grows by a fifth fails and someone looks at why. The link
// preview picture (share.png, named in a page's meta tags) is not loaded by the page, but it is
// held to the same picture limit.
import { fileURLToPath } from "node:url";

import { checkBuild, table } from "./weight.mjs";

// Measured on 2026-10-18 (#1947), following the scripts a page loads: the largest HTML is help.html at
// 39.5 KB, and the largest page in all is /account at 142.6 KB (its script islands and what they
// import). Each plus 20%, rounded up to the next 5 KB.
// Raised on 2026-10-24 (#2617): turning narration on brings the audio choice, the player and the names
// panel into /account/recaps (176.7 KB) and Help's narration steps into help.html (50.3 KB). Each is
// legitimate and was looked at; both budgets are today's largest plus about 5% of headroom.
// Raised on 2026-10-25 (#2520) to 190 KB for the recaps page (187.8 KB), then lowered again the same day
// (#2690): the recap page's DM-only parts (the recaps maker, fix-a-word, the names list, the player and
// the switched panels) load on demand with import(), so the recaps page is 174 KB and the largest page
// is /account at 178.8 KB. The budget is back at 185 KB. A chunk loaded on demand is not part of a page's
// weight, so it has its own limit.
// Raised on 2026-11-11 (#4084) to 186 KB, for one reason: the Story Graph page (/account/web) was at 185.0 KB (the connection panel's
// work in #4155 already moved its banner and button into lazy files), and a website feature's API methods must be named in
// `NAMES_METHODS` in the first download (here `metList`, `answerMet`: about 22 bytes). Nothing else on the page grew; the list
// itself is in a lazy file.
// Raised on 2026-11-17 (#4559) to 187 KB: the Story Graph page's 🌍 Common knowledge button, its state line and refusal words (about
// 0.3 KB) are in the first download; the page was 185.9 KB. Nothing else on the page changed, so nothing was trimmed.
// Raised on 2026-11-19 (#4798) to 188 KB: the party record's API methods must be named in `NAMES_METHODS` in the first download
// (about 1 KB with their types); the page was 187.1 KB after trimming, and the card itself is in a lazy file.
// Raised on 2026-11-22 (#5038) to 190 KB: the campaign's name heading (about 0.7 KB, in CampaignNav, which the Story Graph page loads)
// and the route length and road condition panels' API names, now all in the first download; the page was 189.2 KB. The panels
// themselves are in lazy files. (#4970's guess marks, about 0.2 KB, are in that first download too: the 190 covers both.)
// Raised on 2026-11-23 (#5166) to 192 KB: turning the Questions page's switches on stops the bundler dropping their cards' code,
// so the recaps page (190.8 KB) and the web page (190.3 KB) grow by under 1 KB each. The cards themselves are in lazy files.
// Raised on 2026-11-08 (#3855): the search bar's island is on every page once SEARCH_LIVE is on. Measured with it off and on:
// the island's own chunk is 10.1 KB (4.1 KB compressed); a page with no island of its own also gains Astro's small start-up
// script in its HTML (index.html 15.6 to 21.2 KB, help.html 51.5 to 57.0 KB, 2.2 KB compressed); every page gains 1.2 to
// 11.1 KB in all, and the three heaviest signed-in pages (names 188.3, recaps 191.0, web 192.2 KB) pass 185. Each budget is
// the largest page now plus about 1 KB.
export const budgets = {
  htmlKB: 58,
  totalKB: 194,
  onDemandKB: 45, // the most one chunk loaded on demand may weigh (#2690)
  imageKB: 150, // no picture bigger than this: resize or recompress it, don't drop it
};

const dist = process.argv[2] ?? fileURLToPath(new URL("../dist/", import.meta.url));
const { rows, fonts, problems } = checkBuild(dist, budgets);

console.log(table(rows, budgets));
console.log(`\nFonts loaded: ${fonts.length === 0 ? "none (the pages use the reader's own fonts)" : fonts.join(", ")}`);
if (problems.length > 0) {
  console.error(`\nPage weight problems:\n${problems.join("\n")}`);
  process.exit(1);
}
console.log(`\nEvery page is within its budget (HTML ${budgets.htmlKB} KB, everything ${budgets.totalKB} KB); no picture over ${budgets.imageKB} KB.`);
