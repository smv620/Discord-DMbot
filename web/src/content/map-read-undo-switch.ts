// The Undo of one map's read on World notes (#4698): "↩ Undo what DMbot read from this map" and a "from the {title} map" line on
// the notes it wrote. It stays off until core 0679 (the World notes door's `mapId`, `mapTitle` and `layersBatch`) is deployed, the
// map layers are on (`DMBOT_MAP_LAYERS`) and dev1 has read a map and undone it from the page. Flip it with docs/GO_LIVE.md,
// "MAP_READ_UNDO_LIVE".
export const MAP_READ_UNDO_LIVE = false;
