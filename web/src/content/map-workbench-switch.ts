// The switch of the map workbench on the Maps page (#5523, MapBot slice 5a): a DM sets a map's scale by clicking two points on the
// picture and typing how far apart they are. In a file of its own so the page only asks "is it on?". Switched off until core's
// 0688 (#5524) is deployed and DMBOT_WEB_MAP_WORKBENCH is on, and dev1 has set a scale from the page and seen Undo put it back;
// flip it with docs/GO_LIVE.md, "MAP_WORKBENCH_LIVE".
export const MAP_WORKBENCH_LIVE = false;
