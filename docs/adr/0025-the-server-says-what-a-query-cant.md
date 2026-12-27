# 0025: The server says what a query can't

**Status:** accepted, 2026-12-25. Extends [0021](0021-recorded-facts-when-nothing-is-found.md) and [0022](0022-facts-in-the-cypher-prompt.md)

**Context.** Of 1,500 generated questions the assistant answered 1,317 correctly in Cypher-only mode ([report](../../eval/reports/ai_generated.md)). Six groups made up 111 of the 183 failures. In four of them no better query would have helped: the answer lacked a sentence, not a row. The other two came from a wrong reading of the speed and from counting rows instead of periods. Changes to the whole prompt had brought no measurable gain before ([0024](0024-prompt-model-and-graph-stay.md)).

**Decision.** Four fixes are on the server and don't involve the model.

- **Nothing was changed.** Every answer without a query ends with "If you asked for a change: I can only read, and nothing was changed." A statement that did get an answer, such as "Sara should look at the limit", gets a note. A question with a question mark doesn't.
- **The cause of waiting** (`ai/waiting.py`). A STARVED machine has no command or alarm of its own. The server follows the material flow from it, against the direction for STARVED and with it for BLOCKED, through neighbours that wait for the same reason, to the machine that is down. It names that machine, since when, and the twin's reason. If a neighbour still runs, it says nothing, because short waits are normal. The moment is the one that the question names, the middle of a period, or now.
- **What isn't stored** (`ai/unstored.py`). A list of everyday subjects (money, shifts, tools, nameplates, customers, personal data, emissions, weather, the operator's name) is matched with the question, and the answer names those that it contains.
- **An operator's reason.** The outbox entry for the graph said "requested by an operator" for every such command, and answers repeated it as the motive. The entry now has no reason, like the command in PostgreSQL. The graph says "an operator's command: no reason is stored", because an empty value would look like a failed query. The projection corrects old entries too.

Two are lines in the prompt, and only questions of that kind get them (`cypher_hints`). All other requests stay the same to the letter.

- **Slowed machines:** `speed_setpoint_ratio` below 1 while RUNNING is the slowed time. `speed_actual_ratio` is nearly always a little below 1.
- **Separate periods:** count the rows where a state begins, not all rows.

The example query contains the machine that the question names. With a fixed ID, the model copied it and answered for the wrong machine.

**Alternatives.** Explaining waiting machines in the prompt was rejected: a line about neighbours was there already, and was followed in 17 of 52 cases. Letting the model say what isn't stored was tried in 0024, and lost as much as it won. Recognising every indirect request was rejected, because the sentence is true for any answer.

**Consequences.**

- The graph's schema version is 3, so existing graphs are rebuilt once at the next start.
- A missing subject that isn't in the list is still dropped silently, unless the manager divided the question. New subjects go into the list, with a test for a question that must not match.
- The cause is right for one line of machines with buffers between them. It uses the states of a single second.
- The sentence about changes also follows questions that never asked for one.
- The fixes were measured with Claude Haiku 5.5, not with the configured model on Bedrock.
