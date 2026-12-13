import type { Item } from "../whats-new-types";

export const entry: Item = {
  date: "2026-12-13",
  title: "Set a map's scale yourself",
  what: "Under a map's pins on the Maps page, a DM can click two points on the picture and say how far apart they are. DMbot then uses that scale to measure on the map, and ↩ Undo puts it back.",
  held: "Held until the server has this deployed (migration 0688, with DMBOT_WEB_MAP_WORKBENCH on) and dev1 has set a scale from the page and seen Undo put it back (#5523).",
  order: 194,
};
