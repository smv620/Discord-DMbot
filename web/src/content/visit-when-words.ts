// The words of 📅 Change when on a kept visit (#5408): plain words, the same as Discord's screen (ui/visit_when.py). A refusal
// of the rules is shown in the store's own sentence (memory/visit_when.py), never worded again here.
export const visitWhenWords = {
  button: "📅 Change when",
  heading: "When was it?",
  choiceDay: "A day…",
  choiceLearned: "When it came up",
  choiceUnknown: "Not known",
  dayLabel: "Which day? (Day 12, or a date)",
  dayPlaceholder: "For example: Day 12",
  save: "Save",
  back: "↩ Back",
  hint: "“When it came up” is the day the table first heard of it.",
  saved: "📅 Changed. The visits are in order again.",
  couldNotChange: "📅 Couldn't change it.",
  couldNot: "Couldn't do that just now. Nothing changed. Try again in a moment.",
  notAllowed: "Only the DM can change when something happened.",
  gone: "That visit isn't there any more. Open the page again to see it as it is now.",
} as const;
