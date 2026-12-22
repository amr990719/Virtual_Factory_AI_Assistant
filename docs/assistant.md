# The assistant

The assistant answers questions about the factory from the committed state: PostgreSQL, the knowledge graph and the configuration. It can't change anything. It has no tool that controls a machine or writes to a database, and the simulation never waits for it.

![The assistant explains why CNC-01 was stopped, with its evidence](images/assistant.png)

## Two modes

Every answer and `GET /api/chat/info` carry the mode. The Unity client always shows it.

| Mode | Who plans | Needs |
|---|---|---|
| **Demo** (default) | A deterministic intent router: regular expressions, not a language model | Nothing |
| **LLM** | A model writes a structured plan, and the server checks it | An OpenAI-compatible endpoint |

In both modes the server answers. The model only chooses which question this is, about which asset and which time window. It never writes the answer and never sees stored data: the server's templates look up the values and write the sentences. When the model fails, times out or sends a plan the server refuses, the demo router answers instead and the answer says so.

`AI_MODE=off` switches the assistant off: `/api/chat` answers 503.

## How a question is answered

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

**Generated queries.** In LLM mode, when no template fits, the model may write a read-only Cypher query against the graph schema it is given, with the values that the graph's fixed properties take (area names, failure modes, engineers and their skills, statuses). These come from the configuration, not from a run. The server checks it ([ADR 0018](adr/0018-generated-cypher.md)). If the check refuses the query, the model is asked once more, in the same conversation and within the same time limit, and is told only the reason: never an error from running a query, nor anything stored. A second refused query falls back to the demo router. The server runs the query with a timeout, a limit on the work per row and at most 50 rows, in a transaction that is always rolled back. The answer is labelled "Generated query (validated, read-only)" and shows the query. Switch this off with `AI_ALLOW_GENERATED_CYPHER=false`. No query is ever written for PostgreSQL.

**Stale or missing graph.** If the graph is behind the committed state, the answer says how many steps, and up to which step it is complete. If the graph is unavailable, location, downstream and sensor questions are answered from the configuration and PostgreSQL, and the answer says so.

**Stored text is data.** Event summaries and alert messages are shown as found, never followed, and never sent to the model. The model sees only the question, the selected asset, and the earlier questions of the session with their intents and the assets the user named, and, for generated queries, the graph schema and the configuration's fixed values.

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
| `AI_MAX_TOKENS` | 400 | A plan is short. Reasoning models may need more |
| `AI_TOKEN_LIMIT_FIELD` | `max_tokens` | `max_completion_tokens` for models that refuse the other |
| `AI_SEND_TEMPERATURE` | `true` | `false` for models that take no temperature |
| `AI_MAX_QUESTIONS_PER_MINUTE` | 60 | For everyone together, in both modes. Then 429 |
| `AI_MAX_CONCURRENT` | 4 | Model requests at once |
| `AI_ALLOW_GENERATED_CYPHER` | `true` | |
| `AI_NEO4J_USER`, `AI_NEO4J_PASSWORD` | none | A separate login for generated queries. Only Neo4j Enterprise has roles to make it read-only; on Community, the validator is the protection |

Check a model before relying on it: `uv run python ../eval/ai_evaluation.py --live` asks the evaluation's questions through the configured endpoint, about 110 requests, and reports what the model got right. It reads the `AI_*` lines of `deployment/.env`; environment variables come first. Answers that the demo router had to give count as wrong, and if the endpoint can't be used for the first question, it stops and says why. It also asks the model to plan the reviewer's phrasings. The model must handle structured output; if it ignores `json_schema`, try `json_object`.

Amazon Bedrock works through its OpenAI-compatible endpoint, with a Bedrock API key as `AI_API_KEY`: `AI_BASE_URL=https://bedrock-runtime.<region>.amazonaws.com/openai/v1`. A query that a model puts into a template plan, or an intent in a plan of another kind, is dropped: it would never be used. Qwen3 32B there plans 47 to 48 of 53 template questions right. Of the 18 questions that need a generated query it answers about half: the queries it writes are now mostly right, but it often picks a template that answers part of the question instead ([test results](test-results.md)). Where it does, the answer is about something else, not a wrong number. If that isn't good enough, set `AI_ALLOW_GENERATED_CYPHER=false`: the questions that need a generated query are then called unsupported.

## Evaluation

`uv run python ../eval/ai_evaluation.py` (from `backend/`, with the test databases) writes [eval/reports/ai.md](../eval/reports/ai.md): accuracy for the demo router, for the template path and for generated queries, the rejection rate for invalid plans and queries, the adversarial prompts, which must all be blocked, and how the demo router copes with phrasings written by somebody else. `eval/cypher_fuzz.py` looks for ways past the query validator: data of another run, writes, and queries without bounds. Without `--live`, the LLM paths use scripted providers that return the expected plans; they test everything except the model's own judgement.
