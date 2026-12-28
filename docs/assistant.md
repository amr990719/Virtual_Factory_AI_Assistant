# The assistant

The assistant answers questions about the factory from the committed state: PostgreSQL, the knowledge graph and the configuration. It can't change anything. It has no tool that controls a machine or writes to a database, and the simulation never waits for it.

![The assistant explains why CNC-01 was stopped, with its evidence](images/assistant.png)

## Two modes

Every answer and `GET /api/chat/info` carry the mode. The Unity client always shows it.

| Mode | Who plans | Needs |
|---|---|---|
| **Demo** (default) | A deterministic intent router: regular expressions, not a language model | Nothing |
| **LLM** | A model writes a structured plan, and the server checks it. An optional Cypher-only configuration generates every graph query | An OpenAI-compatible endpoint |

In both modes the server answers from stored evidence. The model plans the query using the user's question and the graph schema. In the default LLM configuration it can choose a server template or write Cypher. When the model fails, times out or sends a plan the server refuses, the demo router answers if templates are enabled.

`AI_MODE=off` switches the assistant off: `/api/chat` answers 503.

## The agents

A question goes through a [LangGraph](https://docs.langchain.com/oss/python/langgraph/overview) workflow: one manager, and ten specialists that report back to it ([ADR 0023](adr/0023-manager-and-specialists.md)).

```mermaid
flowchart TD
    Q([Question]) --> M{{"manager<br/>divides and delegates"}}
    M <--> S[safety]
    M <--> I[situation]
    M <--> F[reference]
    M <-->|"up to 3 tasks at once"| W["query_writer"]
    M <--> C[query_checker]
    M <--> G[graph_reader]
    M <--> R[records]
    M <--> P[reporter]
    M <-.->|templates or demo| T["router, standard_answers"]
    M --> A([Answer])
```

| Agent | Job | Model |
|---|---|---|
| **manager** | Knows the order of the work, divides a question into tasks, and picks who works next from what is reported | Only to divide |
| `safety` | Refuses requests to act, to write and to reveal secrets | – |
| `situation` | Finds the run, the moment and the machines that the question is about | – |
| `reference` | Asks which machine is meant, when that is unclear | – |
| `query_writer` | Writes one Cypher query for one task, and corrects it | Yes |
| `query_checker` | Repairs slips with one possible meaning, and lets only valid read-only queries through | – |
| `graph_reader` | Runs a checked query. If Neo4j can't compile it, the reason goes back to the writer | – |
| `router` | Plans without a model: demo mode, and the fallback when templates are allowed | – |
| `standard_answers` | Answers with the server's own queries | – |
| `records` | Reads what is recorded when a query found nothing, and why a healthy machine waits | – |
| `reporter` | Writes the answer from the evidence | – |

In Cypher-only mode the manager may divide a question that asks for independent facts ("How hot is CNC-04, and how many parts are finished?") into up to `AI_MAX_TASKS` tasks. They are written, checked and read at the same time, and the answer has a numbered part for each. If one can't be answered, the others still are. No agent's model sees stored data or what a query found, so a question whose second half depends on the first stays one task. The log line of each question lists the agents that worked.

The order is in `ai/manager.py`, the specialists are in `ai/agents.py`, and `ai/workflow.py` connects them.

## How a question is answered with templates enabled

1. **Guard.** Requests to act ("stop CNC-01"), writes ("delete the alerts"), code (Cypher, SQL), instructions to the assistant ("ignore your rules") and questions about secrets are refused before anything else. In LLM mode they never reach the model. Questions about past commands ("why did it shut down?") are answered.
2. **Plan.** The router or the model gives a plan: a template intent, a generated query, or "unsupported". The server checks it: known intent, known assets, a window from 10 s to 1 h, nothing extra.
3. **Assets.** A named asset, the selected one ("this machine"), or the one the last answer was about ("it"). If that is unclear, such as "the CNC" with five CNCs, the assistant asks which one, and "CNC-01" is then enough. "And CNC-02?" repeats the question for another asset. An unknown asset (CNC-09) is said to be unknown, and for "machine 7" or "the second CNC" it asks. At most three assets are answered at once.
4. **Evidence.** Server-owned, parameterised queries for PostgreSQL, the graph and the live snapshot. Each answer lists them, with their parameters, up to 50 rows and the step they are complete to.
5. **Answer.** Names the assets, units, run ID and the moment ("as of 401 s, step 401"). Measured facts, the twin's conclusions and things only the simulator knows (an injected fault) are kept apart.

| Intent | Example |
|---|---|
| Machine status | Which machines currently have problems? |
| Abnormal sensors | Which sensors are abnormal, and what are their thresholds? |
| Location and responsibility | Where is CNC-01, and who is responsible for it? |
| Downstream | Which downstream assets depend on CONV-01? |
| Repair and downtime | Which engineer is repairing CNC-01, and how long has it been down? Are there any open work orders? |
| Telemetry trend | How did the temperature of CNC-01 change in the last 2 minutes? |
| First suspicion | When did the twin first suspect a problem with CNC-01, and what were the expected and actual temperatures? |
| Event timeline | What happened to CNC-01 during the last five simulated minutes? |
| Why it stopped | Why was CNC-01 stopped? From the recorded rule evaluations and the graph's causal chain |

Time windows end at the latest step ("the last five minutes"). For another period, such as "between 90 and 150 seconds", the answer covers the whole run up to an hour and says so. Machine status and sensors are always those of the latest step, and the answer says so when the question named a period.

The demo router matches words, so it won't understand every phrasing. It then says that it can't answer and suggests questions. The [evaluation](../eval/reports/ai.md) measures this with phrasings that somebody else wrote.

**Generated queries.** In LLM mode the model may write a read-only Cypher query against the graph schema it is given, with the values that the graph's fixed properties take (area names, failure modes, engineers and their skills, statuses). These come from the configuration. The server first corrects slips that have one possible meaning, such as a relationship written against its only direction, and the answer's notes say so ([ADR 0020](adr/0020-repairing-generated-cypher.md)). Then it checks the query ([ADR 0018](adr/0018-generated-cypher.md)). If the check refuses it, the model is asked again, at most twice, in the same conversation and within the same time limit, with the validator's reason. With templates enabled, a query that is still refused falls back to the demo router. The server runs the query with a timeout, a limit on the work per row and at most 50 rows, in a transaction that is always rolled back. The answer is labelled "Generated query (validated, read-only)" and shows the query. Switch generated queries off with `AI_ALLOW_GENERATED_CYPHER=false`. PostgreSQL queries are server-owned.

**Nothing found.** A generated query finds nothing when the thing never happened, and also when it asked for the wrong thing. The answer says that the query found nothing, and then what the run has recorded for the machines in question (or the whole run): state, health, downtime, stops and starts, alarms and work orders. The server reads these from PostgreSQL. The model doesn't see them ([ADR 0021](adr/0021-recorded-facts-when-nothing-is-found.md)). In Cypher-only mode the same facts follow when the model wrote no usable query and the question is about a machine or an incident. The answer still says that the question couldn't be translated, and its outcome stays `UNSUPPORTED`.

**What a query can't say.** The server adds four things by itself ([ADR 0025](adr/0025-the-server-says-what-a-query-cant.md)). When a question about a STARVED or BLOCKED machine got a generated query, or no query in Cypher-only mode, it names the neighbour in the line that is down, and why. When a question also asks for something that no run stores, such as costs or shifts, it says so. The list of these subjects is in `ai/unstored.py`, and a subject that isn't listed can still be left out silently. An answer without a query says that nothing was changed, in case the question was a request. An operator's command has no stored reason, and the answer says that instead of guessing one.

**Stale or missing graph.** If the graph is behind the committed state, the answer says how many steps, and up to which step it is complete. With templates enabled, location, downstream and sensor questions can fall back to the configuration and PostgreSQL when the graph is unavailable. Cypher-only queries require the graph.

**Stored text is data.** Event summaries and alert messages are shown as found, never followed, and never sent to the model. The model sees the question, the selected asset, the earlier questions of the session with their intents and the assets the user named, and, for generated queries, the graph schema and the configuration's fixed values. The Cypher-only prompt also explains what the stored records mean ([ADR 0022](adr/0022-facts-in-the-cypher-prompt.md)) and receives the normalized machine IDs named in the current question, the earlier user question being continued by an asset-only message and the previous successful model-generated query. Stored result rows stay on the server.

## Using a model

Set these in `deployment/.env` (or the environment of `factory-api`):

```
AI_MODE=llm
AI_BASE_URL=https://api.openai.com/v1      # or any OpenAI-compatible server
AI_MODEL=<model name>
AI_API_KEY=<key>                           # stays on the server
```

A local model works as well, and needs no key. With [Ollama](https://ollama.com), for example, after `ollama pull <model>`: `AI_BASE_URL=http://127.0.0.1:11434/v1` for `factory-api` on this computer, or `http://host.docker.internal:11434/v1` from the Compose container.

| Setting | Default | |
|---|---|---|
| `AI_STRUCTURED_OUTPUT` | `json_schema` | Strict JSON schema. `json_object` for JSON mode only, `none` for endpoints with neither: the prompt then asks for JSON and the server still checks it |
| `AI_TIMEOUT_S` | 20 | Per question: waiting for a free slot, the request and its answer |
| `AI_MAX_TOKENS` | 400 | Per query. A plan is short, but a large model writes long queries for questions with several parts: 600 is safer. Reasoning models may need more |
| `AI_TOKEN_LIMIT_FIELD` | `max_tokens` | `max_completion_tokens` for models that refuse the other |
| `AI_SEND_TEMPERATURE` | `true` | `false` for models that take no temperature |
| `AI_MAX_QUESTIONS_PER_MINUTE` | 60 | For everyone together, in both modes. Then 429 |
| `AI_MAX_CONCURRENT` | 4 | Model requests at once |
| `AI_MAX_TASKS` | 3 | Cypher-only: into how many tasks the manager may divide a question (1 to 5). 1 never divides, and saves a request. In a small check, dividing brought no gain ([ADR 0023](adr/0023-manager-and-specialists.md)) |
| `AI_ALLOW_GENERATED_CYPHER` | `true` | |
| `AI_ALLOW_TEMPLATES` | `true` | Set to `false` in LLM mode for Cypher-only generation |
| `AI_NEO4J_USER`, `AI_NEO4J_PASSWORD` | none | A separate login for generated queries. Only Neo4j Enterprise has roles to make it read-only; on Community, the validator is the protection |

Check a model before relying on it: `uv run python ../eval/ai_evaluation.py --live` asks the evaluation's questions through the configured endpoint, about 110 requests, and reports what the model got right. It reads the `AI_*` lines of `deployment/.env`; environment variables come first. Answers that the demo router had to give count as wrong, and if the endpoint can't be used for the first question, it stops and says why. It also asks the model to plan the reviewer's phrasings. The model must handle structured output; if it ignores `json_schema`, try `json_object`.

Amazon Bedrock works through its OpenAI-compatible endpoint, with a Bedrock API key as `AI_API_KEY` (`AI_BASE_URL=https://bedrock-runtime.<region>.amazonaws.com/openai/v1`). The server drops fields that the plan kind never uses. The prompt describes static and run-scoped nodes, the meaning of recorded fields, expected result shapes and valid Cypher patterns. In the 2026-12-23 evaluation, Qwen3 32B returned the expected rows on 139 of 144 attempts across all 72 generated-query questions (96.5%). The best single run scored 70 of 72. The selected single-request prompt prioritizes generated-query accuracy, with 35 of 53 template questions correct in the broader live evaluation. The [test results](test-results.md) describe the experiments, the routing trade-off and the remaining misses. Set `AI_ALLOW_GENERATED_CYPHER=false` to restrict the LLM to template planning.

## Cypher-only generation

To enable the dedicated generator, use these settings with a configured LLM endpoint and recreate the backend container so it reads the settings.

```dotenv
AI_MODE=llm
AI_ALLOW_GENERATED_CYPHER=true
AI_ALLOW_TEMPLATES=false
AI_MODEL=qwen.qwen3-235b-a22b-2507-v1:0    # recommended on Amazon Bedrock
AI_MAX_TOKENS=600
AI_MAX_TASKS=3
```

**What to expect.** This setup answers about 84 % of new questions correctly: 202 of 240 answers to 120 questions that nothing was tuned on, a third of them hard on purpose. Everyday questions reach 89 %. Lists, totals and unclear references are nearly always right. Questions about history, with several facts, or about facts that are hard to find fail more often. One run can be 5 points better or worse than the next. GLM-5 scored the same for about four times the price. The [report](../eval/reports/ai_unseen_2.md) has the tables, and [test-results.md](test-results.md) the method and what was tried without a gain.

The model returns two fields in one request. `query_spec` briefly identifies the requested rows, filters, fields and ordering, and `cypher` contains the complete executable query or null. The server uses the Cypher field, checks it, and returns its evidence. Prompt examples and relevant schema reminders help the model construct a query. An invalid query can receive two correction requests. An unresolved singular machine reference can receive a clarification question before planning. A model failure or an unsupported question yields an unsupported answer in this mode.

The expanded graph contains the topology, causal records, complete stored event timeline, retained raw sensor readings and machine-state history, the projected simulation clock, latest machine metrics including cumulative downtime, production totals and snapshot-based engineer, buffer and workpiece states. A residual alarm's measured temperature is its prediction plus its residual. Raw histories follow PostgreSQL retention. Snapshot-derived facts carry the time of the latest retained full snapshot. See the [graph schema](graph-schema.md) for all available labels and relationships.

From `backend/`, with the isolated test databases running, these commands exercise the configured LLM with templates disabled irrespective of its default configuration.

```powershell
uv run python ../eval/ai_accuracy.py --live --cypher-only --repeats 2
uv run python ../eval/ai_cypher_only.py --references-only --report-prefix ai_graph_expanded
uv run python ../eval/ai_cypher_only.py --benchmark-repeats 2 --report-prefix ai_graph_expanded
```

The first grades the returned rows of the existing 72 generated-query questions. The reference-only evaluation establishes data coverage independently of the model. The live expanded-graph evaluation also asks the 53 original conversational questions, 30 paraphrased and compositional questions, and 11 additional questions exercising the new graph labels. The conversational evaluation uses independently established graph-answerable facts and records ambiguous references separately.

`eval/ai_unseen.py` asks the 116 questions of `eval/ai_unseen_questions.yaml` and writes the answers for a judge to grade. With `--questions ../eval/ai_history_questions.yaml` it asks 26 others, about problems that are over and about yes or no. `eval/ai_unseen_2_questions.yaml` has 98 newer ones for development. `eval/ai_sealed_questions.yaml` has the 120 that the score above comes from. Use them only to measure a finished change, and don't read them or their failures before, or the score stops being one for new questions.

Before the graph extension, Qwen3 32B returned the expected rows on all 72 questions in one run and 143 of 144 attempts across two runs. The expanded graph's reference queries now verify all 45 well-defined factory conversations and all 113 generated-query and fresh-question references. With the expanded schema and refined prompt, the live model again scored 143/144 (99.3%), including a 72/72 run. It answered 43/45 well-defined factory conversations, 40/41 fresh questions and all 11 newly added operational questions. All four ambiguous references were clarified and all four questions requiring unavailable facts were declined. See the [data coverage](../eval/reports/ai_graph_expanded_references.md), [live execution accuracy](../eval/reports/ai_graph_expanded.md) and [conversational evaluation](../eval/reports/ai_graph_expanded_coverage.md) reports. The scores describe the evaluated question sets. With Qwen3 235B and the agents the same strict benchmark gives [134 of 144](../eval/reports/ai_cypher_only.md), mostly because it leaves out a column that the key expects, and [39 of 45 conversations and 40 of 41 fresh questions](../eval/reports/ai_cypher_only_coverage.md).

## Evaluation

[How the assistant is evaluated](evaluation.md) explains the process, the grading and the judge.

`uv run python ../eval/ai_evaluation.py` (from `backend/`, with the test databases) writes [eval/reports/ai.md](../eval/reports/ai.md): accuracy for the demo router, for the template path and for generated queries, the rejection rate for invalid plans and queries, the adversarial prompts, which must all be blocked, and how the demo router copes with phrasings written by somebody else. `eval/cypher_fuzz.py` looks for ways past the query validator: data of another run, writes, and queries without bounds. Without `--live`, the LLM paths use scripted providers that return the expected plans; they test everything except the model's own judgement.
