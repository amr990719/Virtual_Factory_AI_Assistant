# 0020: Correcting generated Cypher before it is checked

**Status:** accepted, 2026-12-24. Changes the first and fourth points of [0018](0018-generated-cypher.md)

**Context.** Without templates, a refused query is an unanswered question. On questions that this project hadn't seen, the assistant gave up on about one in five because the validator refused two queries in a row. The refused queries were of three kinds:

1. Safe and right, but outside the subset. Most joined two records by an ID instead of a relationship: `MATCH (c:ControlAction {…})-[:TARGETS]->(m:Machine) MATCH (x:MachineMetrics {…, asset_id: m.id})`.
2. Slips with one possible meaning: a relationship written against the only direction that the graph has, a run node without `run_id: $run_id`, a machine with one, `a.b NOT IN list`.
3. Real mistakes. A query often had two, and the model was told of one at a time and asked once.

**Decision.**

- **Paths may be tied by an ID.** A further path is accepted if it shares a node, if one of its properties equals a value in scope (in its pattern, or in a WHERE that joins its conditions by AND alone), or if it names one entity by an ID or name. At most one path of a scope may be none of these. The rule still refuses "every alert with every job". It isn't a security rule: run scoping, read-only access and the work limits don't depend on it.
- **UNION and UNION ALL** may join complete queries. Each part is checked alone, starts with an empty scope and gets its own forced LIMIT, because in Cypher a LIMIT belongs to its part. Column names must agree.
- **`repair` corrects slips of the second kind before `validate`.** It uses the validator's own parser, so it knows the labels in scope. It corrects only what has a single reading: a run node with another run's ID, or a pattern whose direction could mean two things, is left for the validator to refuse. `validate` still never repairs, and its verdict on the corrected text is what counts. A fault in `repair` can therefore spoil an answer but can't widen what runs. The answer's notes say what was corrected, and its evidence shows the query that ran.
- **Two corrections instead of one**, within the same 20 s. A model that repeats a refused query isn't asked again.
- **Reasons say what to write instead:** which label has the missing property, which relationship joins the two labels, how to tie a path. They still name only the schema and the query, never stored data.
- A path in a condition that introduces a variable is refused by the validator. Neo4j refuses it too, but only after planning, when the model can't be told.

**Alternatives.** Dropping the connection rule was rejected: it catches queries that multiply rows and then count them. Sending Neo4j's own syntax errors back was left out, because the planner would then wait for the graph.

**Consequences.** Fewer questions end without an answer. Some of the queries that now run are wrong, where before the assistant said that it couldn't answer: a query that is valid isn't therefore the right one. The measurements are in [test-results.md](../test-results.md). `eval/cypher_fuzz.py` covers UNION, ties by ID and the repaired queries.
