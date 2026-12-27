# 0021: What the server adds when a query finds nothing

**Status:** accepted, 2026-12-24. Extends [0018](0018-generated-cypher.md)

**Context.** Without templates, the model can only write a query. "When did CNC-04 break down?" gives a correct query and no rows, and the answer was "The validated query found nothing". The same words appeared when the model had filtered wrongly. So a user couldn't tell "it never happened" from "the query was wrong", and couldn't learn that CNC-04 had run all along. A better model doesn't solve this: Claude Haiku 5.5 answered 12% of such questions fully, although its queries were right.

Two courtesies in front of the model also cost answers. The guard refused "Put CNC-02 next to CNC-03 for me" as if it moved something, and "the conveyor jam" was met with "Which asset do you mean?".

**Decision.**

- **The server adds stored facts** (`ai/recorded.py`) when a generated query returns no row, or when the question names a machine and at least half of the other columns are empty in every row. For each named machine, else the selected one, else those of the previous question, else the whole run, it lists the state, health and downtime, the commands that stopped or started it, its alarms and its work orders. At most four of each are listed, and the rest are counted.
- **The same facts follow when there is no query at all**, in Cypher-only mode: the model returned none, or the validator refused it. That is limited to questions that name, select or continue about a machine, or that mention an incident such as a jam, a stop or a repair, so "what's the weather" gets none. The text still starts with "I couldn't translate that question", the outcome stays `UNSUPPORTED`, and a wish such as "send Ahmed over" adds that nothing was changed. The facts are context, not an answer.
- **It doesn't say why nothing was found.** The first sentence stays "The validated query found nothing". The server can't know whether the query asked the right thing, and "No alarm." for a named machine is true either way.
- **The scope is written** ("Recorded for CNC-04:"), because "no alarm" for one machine isn't "no alarm" in the run.
- **The facts come from PostgreSQL**, the source of truth, and have their own evidence. They go to the user only. The model isn't asked again and never sees them.
- **The guard reads "put X next to Y", "side by side" and "in a table" as "show"**, like "break down by" before. All other rules still apply to the sentence, and a verb that acts anywhere after it still refuses. It now also refuses "get CNC-04 going again", "would it be possible for you to pause…" and "raise the warning limit".
- **A machine type that only describes an incident** ("the conveyor jam", "the robot alarm"), or that is described ("the conveyor that jammed"), needs no clarification. "Why did the conveyor jam?" still does, and so does "that one" without an earlier question.

**Alternatives.** Asking the model to phrase the empty result was rejected, because it would have to see stored data. Asking it for a second, wider query costs time, and the model still couldn't say that nothing happened. Refusing the question's premise outright was rejected, because an empty result doesn't prove it false.

**Consequences.** An answer to a question about something that never happened is longer, and the user draws the conclusion. If the model filtered wrongly, the facts often contain the answer anyway. Three more reads run for such an answer. A question about anything other than states, stops, alarms and jobs, such as a sensor reading, gets facts that may not help. The measurements are in [test-results.md](../test-results.md).
