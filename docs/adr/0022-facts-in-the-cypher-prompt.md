# 0022: What the stored records mean, in the Cypher-only prompt

**Status:** accepted, 2026-12-24. Extends [0018](0018-generated-cypher.md)

**Context.** The prompt listed labels, properties and relationships, but not what a record stands for. Claude Haiku 5.5 therefore returned no query for "how long did Omar need to reach the belt", although the events are stored, counted waiting time as downtime, and read the current state as history. A model can't derive this from a schema.

**Decision.**

- `CYPHER_ONLY_FACTS` in `ai/llm.py` states what the records mean: which events mark the steps of a repair, that a history row is one step, what downtime includes, which snapshots have no history, and which facts aren't stored at all.
- The prompt also lists the values of `event_type` and `progress`, the buffer IDs and the length of a step. They come from the configuration and the enums, not from stored data, so the rule that the model never sees stored data holds. A test compares them with the graph.
- Problems "in this run" are the alarms, cleared ones too, and the downtime counter. The present state and the open alarms only answer "now". Whether something happened is one query that counts, which gives a row for yes and for no. `cypher_hints` adds the fitting query to the prompt when a question has this form, and the validator refuses a `UNION` part without a `MATCH`, because its constant row would say yes and no at once. This was added after the running app said that a repaired machine had had no problems.
- Only Cypher-only mode gets this. With templates enabled the prompt is unchanged, because the templates already know these meanings.

**Alternatives.** Adding more example queries was rejected: an example teaches one question, and a fact teaches many. Renaming properties in the graph would help every reader, but changes the projection and its consumers.

**Consequences.** The prompt is longer. A wrong line misleads every question that it touches, so each line has to be checked against the code or stored data: one about restart checks was true only until the machine restarted, and it was found by testing. The model declines less often, and more often answers with a related fact. On unseen questions both Haiku and Qwen3 32B, the configured model, gained, so the facts apply to every model. The measurements are in [test-results.md](../test-results.md).
