# Do the skills help?

Three cases, each with a rubric written before any answers existed. Two fresh Claude Sonnet agents answered with the skills and two without. A separate Claude Opus agent graded the answers without knowing which was which.

22 December 2026, points across two runs:

| Case | Without skills | With skills |
|---|---|---|
| [release-decision](release-decision/prompt.md) | 8 of 8 | 8 of 8 |
| [rbi-chatbot](rbi-chatbot/prompt.md) | 8 of 12 | 12 of 12 |
| [nightly-agent](nightly-agent/prompt.md) | 10 of 12 | 12 of 12 |

What this shows:

- **Regulation is where the skills help most.** Without them, both agents said no final RBI model risk rule existed and cited the 2024 draft. The guidance came out on 3 December 2026, too recently for the model to know it.
- **The nightly job gained one point per run:** a failed run has to reach a named person.
- **`eval-harness` made no difference to this answer.** The model already knows that one run per case proves little. What the skill adds is `evalkit.py`, which this case does not test.

Four of the seven skills have no case yet. Two runs per side is a small sample, and the skills and rubrics come from the same author, so read this as a check for skills that do nothing.

The agents were given the skill files to read, so this does not test whether Claude Code picks the right skill by itself. The cases are in the format of `claude plugin eval`, which does. That run is still to do:

```
claude plugin eval . --runs 3 --max-cost-usd 10 --no-publish
```
