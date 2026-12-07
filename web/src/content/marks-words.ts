// The words of the DM's marks of the day (#5420): plain words, the same as Discord's 📌 Mark today (ui/clock). A refusal is shown in
// core's own sentence, never worded again here.
export const marksWords = {
  heading: "📌 Marks of the day",
  lead: "Tell DMbot what day it is in the story, like a season or a moon, and it counts the days from there.",
  none: "No marks yet.",
  labelSeason: "Season",
  labelMoon: "Moon",
  button: "📌 Mark today",
  formLabel: "Today is…",
  hint: "For example: the 10th day of summer",
  save: "Save",
  clear: "Take away",
  saved: "📌 Marked. DMbot counts the days from here.",
  cleared: "Mark taken away.",
  couldNotMark: "📌 Couldn't mark it.",
  couldNot: "Couldn't do that just now. Nothing changed. Try again in a moment.",
  notAllowed: "Only the DM can mark the day.",
  loadFailed: "Couldn't read the marks just now.",
} as const;
