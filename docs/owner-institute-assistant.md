# Ask InstituteAxis: built-in Owner App report and guide questions

This is part of the existing InstituteAxis web application used by the Owner
App. It does not activate a separate subscription, an expiring free trial, an
AI provider, API key, model host, or usage credits. No new runtime dependency,
schema migration or service is required. Ordinary access to the school
software and its existing hosting still needs to be operational. Voice input
uses the existing device or browser dictation capability, where available;
typed requests don't depend on the microphone.

The feature indexes the app's current reports and reviewed Help Center guides
from the working registries. It ranks all entries using multilingual concepts,
source names, and relevance, rather than publishing each example question as
a separate feature. It shows data from the actual scoped report or validated
native calculation (dates, payer names, counts or other supported breakdowns).
A novice may use different wording, and later questions inherit the prior
report or date filters when there's one clear source. It can answer a combined
request when all parts are reliable, or compare two supported periods in the
same dataset. If parts cannot be matched safely, it requests clarification.
Multi-report answers don't silently give one selected report the next follow-up.

The complete source inventory is searchable. This is not an unbounded
generative chatbot: when a question has no matching configured report,
unsupported filters, or no reliable saved datum, it does not guess. It
does not generate SQL, follow external URLs, write school records, or send
questions/results to a third-party AI service. It uses the signed-in owner's
institute and campus scope, and retains only validated context filters.

Examples are acceptance checks, not the set of supported prompts:
- “Fees collected today” then “from the first to today”, then “which children
  paid” shows the matching non-void payment dates and a distinct paying-student
  list, with discounts separate.
- “Compare fees collected today vs yesterday” shows the two periods separately.
- “Who paid at the fee counter today? Also tell me staff attendance today; trial
  balance” can show three independent, scoped data/registered report panels.
- “How do I import students?” retrieves the verified School Migration guide.
