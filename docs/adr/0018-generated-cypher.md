# 0018: Checking generated Cypher

**Status:** accepted, 2026-12-20. Validator rewritten 2026-12-21 after an independent review

**Context.** In LLM mode the model may write a Cypher query when no template fits. Neo4j Community has no roles, so a read-only login isn't available, and the driver's read-routing flag doesn't stop writes on a single server.

**Decision.** The validator is the protection that matters, and `EXPLAIN` is a second check for writes only:

1. **A validator** (`factory/ai/cypher.py`) that rejects rather than repairs. It is a small recursive-descent parser: it accepts the grammar it knows and rejects everything else, instead of looking for known attacks. One statement of MATCH, OPTIONAL MATCH, WHERE, WITH, RETURN, ORDER BY, LIMIT and UNWIND. No writes, CALL, LOAD CSV, subqueries, comments, backticks or backslashes, no namespaced functions, no unknown labels or relationship types, no parameter but `$run_id`, and no keyword as a variable. Patterns are plain nodes and relationships with simple values in their property maps. Variable-length paths go only along topology relationships, at most 10 hops.
2. **Run scoping by construction.** Every node with a run label (SimulationRun, MachineState, Alert, ControlAction, WorkOrder) must have `run_id: $run_id` in its pattern, once. To check this, every node is introduced with a label; a bare `(n)` is accepted only if it is bound earlier in the same scope. The server sets `$run_id`.
3. **`EXPLAIN` must report query type `r`.** This stops writes even without the validator. It doesn't stop `LOAD CSV` or a query for another run: Neo4j calls both read-only.
4. **Bounded work.** The final LIMIT is forced down to 51 or added, so that a result cut off at 50 rows can say so, and paths must share a node. Many rows end at the query timeout or at Neo4j's memory limit, and the backend stops waiting after 10 s. Neither helps against one expression that runs for minutes, or one huge row, which the driver decodes on the event loop that the simulation also runs on. So the validator counts, from above, how many values a clause can handle for one row, and rejects more than 2000. What makes this count depend on the graph's contents isn't allowed: `collect`, pattern comprehensions, `range`, `replace`, `split` and regular expressions. The query returns one row for each item instead.
5. **Nothing stays.** The transaction is always rolled back. Its read mode is only a routing hint, not an access control.

5. **Queries that can only find nothing are refused.** A step between two nodes whose labels are known must be one the graph has, in that direction (`ENDPOINTS`, checked against the projected graph by a test), and FEEDS needs a direction, because both its ends are machines. Otherwise a reversed relationship answers "found nothing", which reads like a true answer.

A refused query goes back to the model once, with the validator's reason and nothing the run stored, inside the same time limit. If the second query is refused too, the demo router answers, and both rejections are noted in the answer and counted in the evaluation.

**The prompt states the validator's rules.** It lists the allowed functions, the relationship types that may take several steps, and what is refused (SKIP, EXISTS, backticks, label tests, map projections). It describes the graph's properties as the projector writes them. `tests/test_ai_prompt.py` and a test against a projected graph keep the prompt, the validator and the graph in step: a rule that only one of them knows costs answers. A refusal of a read outside the subset no longer says that the query must only read: only writes do. *Added 2026-12-22.*

`AI_NEO4J_USER` and `AI_NEO4J_PASSWORD` can give generated queries their own login, for a Neo4j Enterprise server with a read-only role.

**Why a parser.** The first validator scanned tokens for what is forbidden. The review got past it in seven ways, and Neo4j confirmed each as a read-only plan. The worst was a string with `\u0027`: Neo4j turns the escape into a quote before parsing, so the "string" ended early and hid a real `LOAD CSV`. Others reached another run's data through `(s IS MachineState)`, a keyword as a variable, `MATCH ANY (s)`, a pattern inside a property map and quantified paths. All are tests and evaluation cases now. `eval/cypher_fuzz.py` mutates queries and runs what the validator accepts against a graph where every other run's data is marked: the old validator leaked within 10,000 mutations, the new one hasn't in 180,000.

The second round of the review found no leak, but a query that doubled a list twenty times stalled the event loop for 4 s, and a regular expression ran past the timeout. That is why work is counted.

**Consequences.** Some correct read queries are refused, such as ones that need SKIP, `collect`, subqueries, unlabelled nodes or two unconnected paths. That is accepted: the validator must be simple enough to trust. If generated queries aren't worth the risk, `AI_ALLOW_GENERATED_CYPHER=false` switches them off.
