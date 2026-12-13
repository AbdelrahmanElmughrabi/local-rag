---
status: accepted
date: 2026-12-13
---
# Follow-up rewrite with worked examples

Follow-up Questions with words like "there", "it" or "too" were losing what they referred to. The rewrite step returned the follow-up unchanged, so search and the Answer never learned what "there" was; given a correct rewrite, both search and the Answer were right.

We fix follow-ups in the rewrite step by adding three worked examples to `REWRITE_SYSTEM` (resolving "there too", resolving "the red one", and leaving an unrelated new Question unchanged) and matching the user message to the same `Conversation:` / `Follow-up:` / `Standalone question:` shape. Any echoed `Standalone question:` label is stripped before searching, falling back to the original Question if nothing is left.

## Considered Options

- Clearer instructions without examples: still left several "there too" follow-ups unchanged on the default model.
- Passing the Conversation into the final Answer prompt: search would still look for the wrong thing, and earlier Answers could leak in as unsourced facts.
- Adding a fourth example for short fragments such as "notes about bread": brought the "there too" failure back.

## Consequences

- The example text (kitchen table, bike, shoe size) is deliberately unrelated to anyone's Notes.
- The prompt is tuned for `qwen3:4b-instruct`, so re-run the demo eval when the default chat model changes.
- A follow-up with no clear referent may stay unchanged and then usually ends as not found.
