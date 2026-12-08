// The words of the DM's marks of the day (#5420): plain words, the same as Discord's 📌 Mark today (ui/clock). A refusal is shown in
// core's own sentence, never worded again here.
export const marksWords = {
  heading: "📌 Today in the story",
  lead: "Tell DMbot today's date in your story, like \"the 10th day of summer\" or \"two nights after the full moon\". It will remember this.",
  none: "Nothing marked yet. Type today's date below.",
  labelSeason: "Season",
  labelMoon: "Moon",
  button: "📌 Mark today",
  formLabel: "Today is…",
  hint: "For example: the 10th day of summer",
  clear: "Remove",
  saved: (said: string) => `📌 Marked: today is ${said}. DMbot will remember this.`,
  cleared: "Mark removed.",
  couldNot: "Couldn't do that just now. Check the list above, then try again.",
  notAllowed: "Only the DM can mark the day.",
  loadFailed: "Couldn't read the marks just now.",
} as const;
