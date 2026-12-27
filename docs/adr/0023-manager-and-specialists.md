# 0023: A manager directs specialist agents, in LangGraph

**Status:** accepted, 2026-12-24. Replaces "No agent framework" in [0017](0017-assistant.md) and extends [0018](0018-generated-cypher.md) and [0020](0020-repairing-generated-cypher.md)

**Context.** `assistant.py` had grown to almost 700 lines in which the order of the work was spread over nested calls. Questions with several parts were the weakest kind (36 % right with Qwen3 32B), because one query had to fetch unrelated facts. Queries that passed our validator but that Neo4j couldn't compile failed without a correction. The owner asked for a workflow in LangGraph with one manager that knows everything that has to be done and delegates it.

**Decision.**

- **One graph, in the shape of a star.** Every specialist reports back to the manager, and `Manager._next` names the next one from the state. The whole order of the work is in that function. The agents don't call each other.
- **Ten specialists**, each with one job: `safety`, `situation`, `reference`, `query_writer`, `query_checker`, `graph_reader`, `router`, `standard_answers`, `records` and `reporter`. See the [table](../assistant.md#the-agents).
- **Only two use a language model:** the query writer, and the manager for one decision, dividing a question. The rest is code, because its decisions have a right answer that can be computed: what is safe, which machine is meant, whether a query may run.
- **The manager divides a question into at most `AI_MAX_TASKS` tasks** (3), only in Cypher-only mode and only if the wording can have several parts. Each task gets its own query, and tasks run at the same time. If dividing fails, takes more than 30 % of the time, or names a machine that the user didn't, the question stays whole. An undivided question goes to the writer in the user's own words.
- **A compile error goes back to the writer.** When Neo4j's EXPLAIN reports a syntax error, its reason goes the way of a validator refusal, within the same two corrections. The reason is about the query's text: EXPLAIN reads no data.
- **The rules of 0017 stay.** No model sees stored data or what a query found, so the manager can't decide a next step from a result. The server still writes the answer.
- **Nothing is persisted or traced.** There is no checkpointer, because a question takes seconds and the state holds live objects. LangSmith tracing is switched off in the code, because it would send questions and rows to a third party if the environment asked for it.

**Alternatives.** A supervisor model that picks the next agent at every step would cost a model request per step, and would have to guess what the state already says. Agents that read results and plan again would need stored data in a prompt. Dividing by rules alone can't tell "which stopped first, and who repaired it" (one query) from two independent questions.

**Consequences.** LangGraph brings langchain-core and langsmith with it. It doesn't make answers more accurate by itself; the larger model, the prompt and the manager's division do. On the unseen questions, the usual mix rose from 66 % to 82 % right, of which dividing adds about 4 points in that round and nothing in the round before, so its own effect isn't certain. A later check on 18 divided questions, asked twice, had 23 of 36 right with and without dividing, for 3.5 instead of 1.3 requests per question. The hard questions didn't gain from the prompt or the manager. A divided question costs one more request, and the median question takes 2.1 s instead of 0.8 s, mostly because of the larger model. The measurements are in [test-results.md](../test-results.md).
