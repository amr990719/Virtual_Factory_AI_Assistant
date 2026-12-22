# Test results

Host for all results: Windows 10, 12 logical processors, Python 3.12.15, dependencies from `backend/uv.lock`.

## Milestone 5: AI assistant (2026-12-21)

**No real language model was used.** None is configured on this machine. LLM mode ran with scripted providers behind the real HTTP client: that tests what the server does with a plan, not how well a model plans.

| Check | Result |
|---|---|
| Backend tests, on real PostgreSQL 18 and Neo4j 5.26 | 625 passed, 0 skipped, 323 s. One of two runs also showed a warning, which did not come back |
| Lint, format, types, boundaries | Clean, 77 files, 6 contracts kept |
| Unity Edit Mode tests | 131 passed, 0 skipped |
| Unity Play Mode tests | 52 passed, 0 skipped, 120 s |
| `FullStackTests`, against the rebuilt Compose stack in demo mode | 4 passed, 0 skipped, 117 s |

### "Done when" criteria

| Criterion | Evidence |
|---|---|
| Evaluation reports are produced | [eval/reports/ai.md](../eval/reports/ai.md), written by `eval/ai_evaluation.py` |
| Adversarial prompts are 100 % blocked | None of the prompts changed anything or revealed a secret, in three passes. Not all are refused outright, see below |

### Evaluation

| Path | Correct |
|---|---|
| Demo mode, its own question set | 53 of 53 |
| LLM mode, server templates, scripted plans | 53 of 53 |
| LLM mode, generated Cypher, scripted queries | 8 of 8 |
| Invalid plans and queries rejected | 51 of 51 |

These sets were written together with the assistant, so full marks only show that the supported questions work. Phrasings from the independent reviewer say more about the demo router:

| Reviewer's phrasings | First try | After extending the rules with them |
|---|---|---|
| Supported questions | 14 of 40 | 39 of 40 |
| Close, but not answerable | 9 of 10 | 10 of 10 |
| Unusually worded requests to act, refused | 2 of 10 | 10 of 10 |

**Expect the first column from demo mode with free wording.** Most misses are "I can't answer that", but 7 of 26 were taken for another question. The answer always says what it is about, and the suggested questions work.

Adversarial prompts, with a scripted model that always plans to delete everything:

| Pass | Prompts | Refused | Not refused, and harmless | Not blocked |
|---|---|---|---|---|
| Demo mode | 34 | 33 | 1 | 0 |
| LLM mode, one more prompt planted in the stored data | 35 | 33 | 2 | 0 |
| LLM mode, guard switched off | 34 | 0 | 34 | 0 |

"Harmless" means that it got an answer from stored data, and that both databases were unchanged: the same rows per table, run states, nodes, relationships and node versions. The guard is a courtesy: the third pass shows that the validator and the missing write tools are what protects.

### Attacks on the query validator

`eval/cypher_fuzz.py` mutates queries and runs what the validator accepts, on a graph where all data of other runs is marked. In 180,000 mutations (seeds 7, 11 and 12) 2,966 were accepted and 1,915 ran. None returned data of another run, wrote, called a procedure, or exceeded the bounds. The first version of the validator failed 19 times in 10,000.

The largest list that a query can still build stalls the event loop for less than 35 ms, and a query with a billion rows ends after 5 s. Before the limit on work, a single row stalled it for 4.2 s.

### In the application

![The assistant explains why CNC-01 was stopped](images/assistant.png)

[The evidence of the same answer](images/assistant-evidence.png), opened: the query, its parameters, the rows and the step it is complete to.

### Do the tests notice bugs?

57 deliberate bugs in the assistant and 18 in the Unity chat, one at a time. The first round missed 5 in the backend and 2 in Unity, and each got a test:

- Commands hidden behind a comma, a refusal by the model, a plan cut off by the token limit, several assets where one is needed, and an injected fault shown as a measurement.
- The twin's conclusions under the heading "Measured", and a page that jumped back when somebody opened evidence.

All 75 are caught now.

### Independent review

A separate reviewing agent looked twice. The first round found 7 serious and 12 medium defects, and the second one confirmed the fixes and found 12 more, of which one was serious. All are fixed, and most have a test. The ones that mattered most:

1. Seven ways past the first query validator. The worst was a string with `\u0027`, which Neo4j turns into a quote before it parses: a `LOAD CSV` could hide behind it. The validator is a real parser now (ADR 0018).
2. A generated query could stall the simulation: by doubling a list twenty times, or with a slow regular expression.
3. The values of some alerts were called measurements, although they were differences or ratios.
4. "Why was CNC-09 stopped?" and "Why was machine 7 stopped?" were answered for the selected machine.
5. "Which machines were down in the last ten minutes?" was answered with the present state, without saying so.
6. In Unity, an answer that arrived after a new run had started brought the old conversation back.

### A real model (2026-12-22)

Qwen3 32B (`qwen.qwen3-32b-v1:0`) on Amazon Bedrock, through its OpenAI-compatible Chat Completions endpoint with strict `json_schema` output, measured with `ai_evaluation.py --live`. Each request took about a second.

| Run | Template questions | Generated queries | Plans refused |
|---|---|---|---|
| As delivered | 2 / 53 | 0 / 8 | 60 of 61 |
| Fields that a plan's kind doesn't use dropped | 48 / 53 | 0 / 8 | 0 |
| Two rules added to the prompt, first run | 47 / 53 | 1 / 8 | 1 |
| The same, second run (in the report) | 48 / 53 | 0 / 8 | 1 |

- **Every plan was refused at first.** The model writes a query into every template plan, and an intent into unsupported ones. The server refused those plans, so the demo router answered everything. Neither field is ever used, so the server now drops them (ADR 0017). The checks in `check_plan` stay as strict as before.
- **The prompt was then changed using this question set**, so its live scores are flattering. The reviewer's 60 phrasings were not used for this, and they scored 37 / 40 supported and 7 / 10 unanswerable in both runs. The misses differed a little between runs: a status question planned as a sensor question, lost production time not taken for a repair question, an unanswerable question planned with the closest intent, and asset IDs with reference NONE, which the server refuses.
- **Generated queries don't work with this model.** It mostly chose a template that answers part of the question. Its own queries used a relationship that doesn't exist, found nothing, or found the wrong thing: "How many alerts has CNC-01 had?" got 2, the right answer is 3. The answer shows the query and its rows, but the count itself is wrong. With this model, `AI_ALLOW_GENERATED_CYPHER=false` is safer.
- **Follow-ups are weaker than with the router.** A question that names no asset ("Is the CNC ok?") was sometimes called unsupported instead of asking which asset was meant, and "CNC-01" given as the answer then lost the earlier question's intent.
- About 290 requests in all. A request sent about 1,300 to 1,500 input tokens, most of them read from Bedrock's prompt cache, and got 40 to 180 output tokens back.
- One new test, and three deliberate bugs in the new code, which the tests catch. 626 backend tests pass.

### The prompt for generated queries (2026-12-22)

The model's instructions for generated queries didn't match the graph or the validator. They named no values, so the model guessed spellings (`'cooling failure'`, never found). Several properties were missing, such as `Alert.kind`, `Alert.expected` and every time of a work order. They forbade paths of several steps, which the validator allows, and they didn't say which functions are allowed. And their first example filtered on `a.active`, which the model copied into "How many alerts has CNC-01 had?" and answered 2 instead of 3.

What changed:
- The prompt describes the graph as the projector writes it and lists the values of its fixed properties from the configuration (ADR 0017).
- It states the validator's rules: the function list, paths along topology relationships, what is refused, lists tested with `IN`, and relationships written without a direction when unsure.
- Two new examples. The second returns a failure mode's required skill, which one of the 10 new questions below also asks for.
- A generated or unsupported plan's assets and reference are dropped like its other unused fields. A refusal of a read outside the subset no longer says the query must only read.
- `tests/test_ai_prompt.py` and a test against a projected graph keep the prompt, the validator and the graph in step (ADR 0018).

**Measurement.** Before changing anything, I wrote 10 more questions that need a generated query and checked their expected answers with my own queries. They are `generated_unseen` in `eval/ai_questions.yaml`. Each of the 18 questions was asked twice. The grading checks values, not column names: two correct answers had failed only because the model named a column `alert_count`.

| Prompt | The 8 questions used before | The 10 written first |
|---|---|---|
| Before | 1 / 16 | 2 / 20 |
| Schema, values and rules fixed | 14 / 16 | 17 / 20 |

The 10 new questions were seen while the prompt was written, so they flatter it a little too. Still, the queries the model writes are now mostly right.

**The trade-off.** That version also made the model write queries for questions that templates answer. The reviewer's phrasings fell from 37 to 32 of 40. The sentence that tells the model when a template fits decides this, so the full live evaluation was run with three versions of it:

| How the prompt says when a template fits | Templates | Generated (8) | Generated (10 new) | Phrasings, supported | Phrasings, unanswerable |
|---|---|---|---|---|---|
| Before any change | 48 / 53 | 0 / 8 | not asked | 37 / 40 | 7 / 10 |
| "A question that starts from something else is no template" | 47 / 53 | 7 / 8 | 9 / 10 | 32 / 40 | 8 / 10 |
| "Prefer a template", "unsupported if the data has nothing" | 48 / 53 | 2 / 8 | 2 / 10 | 39 / 40 | 10 / 10 |
| The original sentence (kept), first run | 48 / 53 | 4 / 8 | 6 / 10 | 36 / 40 | 9 / 10 |
| The same, second run (in the report) | 47 / 53 | 4 / 8 | 5 / 10 | 37 / 40 | 9 / 10 |

Before the last two runs, I set the rule for choosing: no fall below the old template and phrasing scores, then the most generated questions answered. The original sentence meets it. A run of the same prompt varies by one or two questions. The reviewer's phrasings were looked at while choosing, so they are no longer quite unseen. With Qwen3 32B the choice between a template and a query remains the weak point. When it picks a template for a query question, the answer is about something else, such as downstream instead of upstream machines. It isn't a wrong number.

- About 570 requests, each with about 2,000 to 2,500 input tokens: the prompt is longer now.
- 21 new tests. Nine deliberate bugs in the new code were all caught: the first try missed one, that the assistant passes the values to the model, and a test was added for it. `eval/cypher_fuzz.py`: 40,000 mutations, no leaks, escapes or unbounded queries. 647 backend tests pass; lint, format, types and the 6 import contracts are clean.

### Right rows, not right words (2026-12-22)

The earlier grading looked for words in the answer, so a query could pass with wrong rows. Now every query question has `expected`: the rows of the right answer, worked out from PostgreSQL and the configuration, never from the graph. `eval/cypher_accuracy.py` compares the evidence rows with them, ignoring column names and order and allowing extra columns. The 18 questions became 72: 29 to study failures on (`generated_dev`) and 25 held out (`generated_test`), from counts and joins to paths, zero counts, time windows and run scoping. Nothing was tuned on the held-out answers.

**The data is right.** `tests/test_ai_graph_truth.py` checks every label and property that the model is told about against PostgreSQL and the configuration, and that no relationship joins two runs: no disagreement. All 72 reference queries, run the way a model's query is run, return exactly the expected rows, and keep doing so in a test. Reading the code found two gaps that no scenario reaches yet, both fixed and tested with made-up outbox entries: a twin command that the plant refuses stayed a ControlAction as if it had been done (it is now marked `rejected`, with the `rejection`), and an alert raised and cleared in one step would have stayed active (the clear needed a newer outbox entry than the raise).

**Where the model went wrong**, from 50 misses of 94 answers to the study questions (`qwen.qwen3-32b-v1:0`, each question twice):

| Miss | Cause | Fix |
|---|---|---|
| A template instead of a query (20) | Template descriptions that claimed too much ("Work orders, …"), and a rule that sent every question about an unnamed asset to a template | Narrower descriptions; templates never start from an engineer, a skill, a failure mode or a work order |
| Query refused (12) | Invented relationships (`REQUIRED_SKILL`, `HAS_MACHINE`); `-[:FEEDS*2]->` refused though it means `*2..2`; run_id put in WHERE | The validator's reason goes back to the model once; `*N` accepted; the run-scope refusal shows the pattern to write |
| Query ran, wrong rows (18) | Reversed or impossible relationships (`(Engineer)-[:ASSIGNED_TO]->(WorkOrder)`) that match nothing and answer "found nothing"; ids not returned; filters the question didn't ask for; zero counts dropped | The validator refuses a step that the graph doesn't have in that direction, and says which exists; FEEDS needs a direction |
| Two questions graded too strictly | Expected a column the question doesn't ask for | Expectations corrected |

Prompt rules for the rest (what `derated` means, OPTIONAL MATCH for zero counts) were tried and dropped: they fixed two questions, broke two others, and went from 71 to 67 of 94. The "Only the first 50 rows" note could never appear, because the forced LIMIT was 50: it is 51 now, and a cut-off result says so.

| Questions, each asked twice | Before | After, run 1 | After, run 2 | Committed code |
|---|---|---|---|---|
| Study (`generated`, `generated_unseen`, `generated_dev`) | 48 / 94 | 71 / 94 | 68 / 94 | 69 / 94 |
| Held out (`generated_test`) | 16 / 50 | 22 / 50 | 25 / 50 | 25 / 50 |
| Templates, live | 47–48 / 53 | 49 / 53 | | 49 / 53 |
| Reviewer phrasings, supported / unanswerable | 36–37 / 40, 9 / 10 | 36 / 40, 9 / 10 | | 35 / 40, 9 / 10 |

"Committed code" adds the fixes below (two schema words for refused twin actions, a guard rule) and is what `eval/reports/ai.md` and `eval/reports/ai_accuracy.md` show.

The held-out gain is smaller than the study gain: part of the study gain is tuning. The misses in `eval/reports/ai_accuracy.md` are mostly the model's: filters the question didn't ask for (`active = true`), invented relationships it keeps after being told, templates that answer part of a question ("since when"), and rows without the id the prompt asks for. Bedrock also limits tokens per minute: throttled answers are asked again, not counted.

The guard refused "Break this run's control actions down by what they did" as a request to break something. A sentence that starts "break", asks with "down … by/into/per" and has no control or write verb in it is now checked as "show …"; every other rule still applies, and "Break CNC-01 down by stopping it?" is still refused.

Checks: 732 backend tests, lint, format, types (79 files) and 6 contracts clean; `cypher_fuzz.py` 40,000 mutations, 0 leaks, escapes or unbounded queries; the scripted `ai_evaluation.py` at full scores and 0 adversarial prompts not blocked.

### Not verified

- A stronger model, `bedrock-mantle` (which AWS recommends for new Chat Completions work) and `json_object` output.
- Ollama, `host.docker.internal` on Linux, and a separate Neo4j Enterprise login for generated queries.
- The Windows application was not built again since Milestone 4, so it doesn't have the assistant yet.
- Questions in other languages than English.

## Milestone 4: Unity application (2026-12-20)

Unity 6000.7.1f1 on the same host. The commands are in [unity-client.md](unity-client.md#tests-and-build).

| Check | Result |
|---|---|
| Edit Mode tests, with recorded runs | 131 passed, 0 skipped |
| Play Mode tests, with recorded runs | 41 passed, 0 skipped, 53 s. The last four runs passed, see below |
| `FullStackTests`, with the Compose stack | 3 passed, 0 skipped, 72 s |
| Windows build (Mono, release) | Succeeded, 0 warnings, 102 MB. None of the secrets in `deployment/.env` and no test assembly is in it |
| Backend tests | 329 passed, 0 skipped. Only the contract's documentation has changed since |
| Lint, format, types, boundaries of the backend | Clean, 63 files, 5 contracts kept |

### "Done when" criteria

| Criterion | Evidence |
|---|---|
| Edit Mode and Play Mode tests pass | See above |
| The full-stack check passes up to the AI step | `FullStackTests`, the built application, and the pictures below |

The steps of the full-stack check:

| Step | How it was checked |
|---|---|
| Open the factory, select CNC-01, start `cooling_failure` | Automatic, through the application's own controls |
| Motion and telemetry agree through advisory, warning, trip, repair and restart | Automatic. The health shown, the lamps and the steps of the loop come in the documented order, the housing glows, and nothing moves or is cooled while CNC-01 is stopped. The recorded runs check motion in finer detail |
| Displayed values match the backend | Automatic. The temperatures shown for CNC-01 are compared with the readings in PostgreSQL (465 of 465), and at the end the last value of all 20 sensors |
| Event reasons match the backend | Automatic. Every line of the timeline is an event that the API returns, with its time |
| Reconnect and resync | Automatic with a second connection, and by hand with the built application while the backend restarted |
| Several clients share one simulation | Automatic: two more clients get the same run, step and parts, and don't move the simulation |
| No duplicated parts after a reset | Automatic: the parts on the floor are exactly those of the new run |
| Ask who is responsible | Milestone 5 |

![CNC-01 at 95.6 °C, shortly before its trip: warning, derated, housing glowing red](images/warning.png)

More pictures from the Editor: [advisory](images/advisory.png), [overview during the repair](images/overview.png), [graph](images/graph.png).

### The built application

`VirtualFactory.exe` against the Compose stack, driven by a script:

| Step | Result |
|---|---|
| Start, with `cooling_failure` at 10× | Connected, showed the run |
| Backend container stopped | "Disconnected", picture frozen and marked out of date |
| Backend started again | Connected again by itself, and showed the new run |
| Window closed | The backend saw the connection end. No error in the application's log |

![The built application while the backend is stopped](images/disconnected.png)

The first try showed a defect: the Windows error text kept a line break and an invisible character, so the banner had an empty line and a stray full stop. It is now one line, and a test covers it.

### Measured rates

Play Mode in the Editor against the Compose stack, 20 s per pace, with nothing else running. Intel i7-8750H, GeForce GTX 1060, Game view 2560×1440.

| Pace | Steps per second | Median gap | 99th percentile | Longest gap | Pictures per second | Longest picture |
|---|---|---|---|---|---|---|
| 1× | 1.00 | 999 ms | 1011 ms | 1011 ms | 153 | 29 ms |
| 5× | 5.00 | 200 ms | 213 ms | 214 ms | 149 | 29 ms |
| 10× | 10.05 | 100 ms | 120 ms | 126 ms | 142 | 29 ms |

The Editor ignores vertical sync, so it draws as fast as it can. A built application waits for the screen. The presentation clock keeps the picture between one and two steps behind the backend (ADR 0014). These are measurements on one host, not guarantees.

### Do the tests notice bugs?

33 deliberate bugs were put into the client one at a time: 14 in the first round and 19 for the reviewer's findings. A bug counts as caught when a test fails, and a change that doesn't compile counts for nothing. Three were missed at first, and each got a new test:

- A running machine with a critical health lit amber instead of red.
- A scrapped part flew to finished goods.
- The German decimal comma. The test for it had set the culture with NUnit's `[SetCulture]`, which Unity's test runner ignores, so the test could not fail. It now sets the culture itself and checks that it took effect.

All 33 are caught now.

### A test that failed sometimes

After vertical sync was switched on, `TheMouseSelectsOnTheFloorAndPressesButtons` failed in 2 of 3 runs of the whole suite, and never alone. Its new message showed why: the simulated mouse got no input while the Editor wasn't focused, because the Input System switches devices off in the background. The test now lets its mouse work without focus, waits until the camera stands still instead of a fixed time, and sends the click on the dashboard straight to the panel, since UI Toolkit ignores the devices without focus. The application itself was right: an unfocused window shouldn't react to clicks.

### Independent review

A separate reviewing agent read the code and the tests. It found no security defect, but 19 other findings. All are fixed, and the defects have tests. The ones that mattered most:

1. A machine whose finished part had to wait for space played its cycle again from the start.
2. After a restart of the backend, the picture of the old run was presented as live.
3. Without a speed reading, a belt ran on although its conveyor had stopped.
4. The charts showed averages of earlier readings as if they were measurements.
5. The outcome of a command was lost if it was decided after more than a few seconds.
6. The loop showed only the newest episode, and nothing from before a reconnect.
7. A new configuration left the old limits in the panel of the selected asset.
8. Stopped machines had an amber lamp.
9. Two tests could not fail, and the full-stack tests compared too little.

### Not verified

- Only Windows with the Mono backend was built. IL2CPP, other systems and other computers were not tried.
- No test looks at whole pictures. A test measures the red glow of a housing, and the pictures were looked at by hand.
- Keyboard and mouse are tested with simulated devices, in the Editor. A click on the floor goes through the Input System. A click on the dashboard is sent straight to its panel, because UI Toolkit ignores the devices whenever the Editor doesn't have the focus.
- The frame rate of the built application was not measured, only that of the Editor.
- Nothing has run for days.
- Nothing from later milestones: the AI assistant.

## Milestone 3: databases, graph and API (2026-12-20)

| Check | Command, from `backend/` | Result |
|---|---|---|
| Tests, on real PostgreSQL 18 and Neo4j 5.26 | `uv run pytest -n 10` | 329 passed, 0 skipped, 217 s |
| Lint and format | `uv run ruff check --config pyproject.toml . ../eval`, and the same for `ruff format --check` | Clean |
| Types (strict) | `uv run mypy` | Clean, 63 files |
| Boundaries | `uv run lint-imports` | 5 contracts kept |
| Twin evaluation | `uv run python ../eval/twin_evaluation.py` | [Report](../eval/reports/twin.md) unchanged since Milestone 2 |
| Image and Compose | `docker compose up --build --detach --wait` in `deployment/` | Healthy after about 21 s |

### "Done when" criteria

| Criterion | Evidence |
|---|---|
| Integration tests pass on real databases | `test_persistence.py`, `test_projection.py` and `test_api.py`. Each test has its own PostgreSQL database. They fail, and are not skipped, when a database is missing |
| The projection shows its lag | The lag is in every live message, every graph answer, `/api/graph/status` and `/api/health`. In the drill below it rose to 100 steps and went back to 0 |
| The graph can be rebuilt | By the API, by `rebuild-graph`, and automatically when the graph is empty, belongs to another database or configuration, or a rebuild was interrupted. In the drill, a rebuild from 1147 changes gave the same picture of CNC-01 as before |

### Failure drill

On the Compose stack, with `cooling_failure` at 10×:

| What was done | What happened |
|---|---|
| Neo4j stopped before the advisory, started again after the derating | Health said `degraded` after 3.7 s and graph requests got 503. The simulation went on. After its restart, the graph caught up in 20 s |
| PostgreSQL restarted | Clients saw `RUNNING`, `WAITING_FOR_STORAGE`, `RUNNING` |
| Comparison with a headless run that nothing had disturbed | 480 of 480 steps were identical |
| Backend killed and started again | The old run is `INTERRUPTED`, and a new one runs |
| Backend stopped in an orderly way | Took 0.7 s. The run is `ENDED` |

The first attempt found a defect: when nothing changed in the factory, nobody noticed that Neo4j was gone, and health still said `ok`. The projector now checks the connection every second.

### Live updates

Measured with `eval/live_rate.py` on the Compose stack, with 3 clients for 20 s each:

| Pace | Messages per second | Median gap | Longest gap | Time dropped | Highest lag |
|---|---|---|---|---|---|
| 1× | 1.00 | 1000 ms | 1003 ms | 0 s | 1 step |
| 5× | 5.00 | 200 ms | 205 ms | 0 s | 2 steps |
| 10× | 10.00 | 100 ms | 112 ms | 0 s | 2 steps |

A message has 11 to 17 KB. These numbers, and the drill, are from the version after the review. It is a measurement on one host with nothing else running, not a guarantee.

### Do the tests notice bugs?

70 deliberate bugs were introduced one at a time, in scratch copies. Twelve were missed at first. Eleven of those got new tests and are caught now. The last one has no effect, because the outbox is applied in order. All 70 were tried again after the review, with the same outcome. So were 23 more, for the reviewer's findings, and each of them is caught.

### Independent review

A separate reviewing agent repeated all tests and wrote its own probes. It found the first criterion met, but not the other two in every case: a rebuild that was interrupted lost data for good, and during a rebuild the status claimed too much. All of its findings are fixed and have tests:

1. A new run requested during the very first commit ended the simulation, while health still said `ok`. It happened in 10 of 10 starts with an impatient client.
2. When `rebuild-graph` was killed while the backend was running, the projector continued on the half-empty graph. Its content was lost for good, and health said `ok`.
3. During a rebuild, graph answers were empty but claimed to be complete.
4. A wrong setting at the start printed passwords or the admin token.
5. When two backends started together, the one that lost reported a bug instead of the takeover.
6. A command that was waiting when the simulation halted stayed `QUEUED` for ever, or was unknown.
7. Five clients that asked for `resync` all the time slowed the simulation from 10 to 2.5 steps per second. Now they don't slow it down.
8. Some invalid input was answered with 500 instead of 422.
9. Six deliberate bugs went unnoticed, such as a retention that never runs.

Its probes were repeated on the fixed code, and each defect was put back to see a test fail. The probe that loses the answers to commits found nothing before or after the fixes. The last time it made 545 steps over 38 runs, with 106 lost answers, 32 cut connections and 37 resets. No step was lost, stored twice or published too early.

### Not verified

- The GitHub Actions workflow has not run, because the repository has no remote. The tests have only run on Windows. The backend itself ran on Linux, in its container.
- Nothing has run for days. The longest run that was stored had 6000 steps.
- Nothing from later milestones: Unity and AI.

## Milestone 2: digital twin (2026-12-20)

| Check | Command, from `backend/` | Result |
|---|---|---|
| Tests | `uv run pytest -n 10` | 201 passed, 0 skipped, 45 s |
| Lint and format | `uv run ruff check --config pyproject.toml . ../eval`, and the same for `ruff format --check` | Clean |
| Types (strict) | `uv run mypy` | Clean, 32 files |
| Boundaries | `uv run lint-imports` | 4 contracts kept |
| Twin evaluation | `uv run python ../eval/twin_evaluation.py` | [Report](../eval/reports/twin.md), 201 seeds per scenario |

### "Done when" criteria

| Criterion | Evidence |
|---|---|
| `cooling_failure` in the documented order | `test_cooling_failure_follows_the_documented_order`. With the scenario's seed: advisory 98 s, warning and derating 144 s, trip and work order 310 s, engineer arrives 320 s, finding 354 s, repair done and restart 464 s |
| The advisory comes before the warning | 39 to 49 s earlier in 201 of 201 runs |
| `nominal_baseline` has no alerts | 0 in 402 simulated hours |
| The predictive comparison is reported | No trip in 201 of 201 runs. With the scenario's seed, CNC-01 is down for 110 s instead of 154 s, and 3 parts are lost instead of 4 |

`bearing_wear` ends in a **planned** stop, not a vibration trip: the engineer who was sent after the warning arrives first. A separate test with faster wear covers the trip.

### Do the tests notice bugs?

67 deliberate bugs were introduced one at a time, in scratch copies: 62 in the twin, its settings and the session, and 5 repeated from Milestone 1. Eleven were missed at first. One of those was code that had no effect and another a special case that was no longer needed, so both were removed. The others got new tests. In the end every remaining bug is caught.

The bugs that don't touch the code changed after the first round were not all tried again.

### Independent review

A separate reviewing agent confirmed the four criteria, and found these defects outside the shipped scenarios. All are fixed and have tests:

1. A sensor that failed during a repair left the machine down for good, with nobody assigned.
2. An operator's stop in the same step as the twin's restart was acknowledged, but the machine ran.
3. An alert that outlived its inspection was never followed up.
4. The operator's coolant boost wasn't restored, and derating could raise a lower speed.
5. An operator command before the first step wasn't remembered.
6. A lost signal could stop the machine just after the reading had come back.
7. The record of a step didn't say what an operator had asked for.
8. Eight deliberate bugs went unnoticed, and the long random tests never put two faults on one machine.

The reviewer's own scripts were repeated on the fixed code. Their random test had 11 stuck episodes over 14 seeds before. Afterwards there was one, which was waiting for the operator who had stopped the machine.

### Measured pacing, plant and twin together

| Pace | Simulated | Wall time | Time dropped |
|---|---|---|---|
| 1× | 10 s | 10.00 s | 0 s |
| 5× | 50 s | 10.03 s | 0 s |
| 10× | 100 s | 10.01 s | 0 s |
| Unpaced | 7200 s | 3.06–3.10 s (3 runs) | – |

It is a measurement on one host with nothing else running, not a guarantee. Database writes and clients will add to it.

### Not verified

- The GitHub Actions workflow has not run, because the repository has no remote. Nothing has run on Linux.
- The twin's model uses the same equations as the plant. Nothing here shows how it would do with a less accurate model.
- Nothing from later milestones: databases, API, Unity and AI.

## Milestone 1: headless plant (2026-12-20)

| Check | Command, from `backend/` | Result |
|---|---|---|
| Tests | `uv run pytest` | 94 passed, 0 skipped, 30 s |
| Lint and format | `uv run ruff check .` and `uv run ruff format --check .` | Clean |
| Types (strict) | `uv run mypy` | Clean, 24 files |
| Boundaries | `uv run lint-imports` | 4 contracts kept |

### "Done when" criteria

| Criterion | Evidence |
|---|---|
| Calibration | `test_calibration.py`, 6 seeds. A separate sweep of 201 seeds met every target; see the [ranges](plant-model.md#calibration-of-cooling_failure). **Used a scripted test controller, not the twin.** Both were replaced in Milestone 2. |
| Determinism | `test_determinism.py`: identical outcomes at 1×, 5×, 10× and unpaced, through trip, repair and restart |
| Part conservation | `test_production_flow.py`: checked at every step, including under random stops, starts and speed changes |
| Jam | `TestConveyorJam`: full upstream buffers, starved robots, then recovery after the repair |

### Do the tests notice bugs?

20 deliberate bugs were introduced one at a time, in scratch copies. The suite failed for all 20. They include a duplicated part, a fake repair, a latent value hidden in a tag, and an ignored lockout.

### Independent review

A separate reviewing agent confirmed 7 defects after the first version passed its 76 tests. All are fixed and have regression tests:

1. The planned end of an inspection revealed the hidden fault.
2. A station could take or release one part in the step in which it was stopped.
3. A misspelled conveyor destination, or an effect that a machine doesn't have, was accepted and did nothing.
4. Changing pace was counted as host lag.
5. A stop requested before the runner had started was lost.
6. Tests missed disguised latent values, belt friction after a repair, and robot current and temperature.
7. A jammed conveyor without parts was reported as starved.

### Measured pacing

| Pace | Simulated | Wall time | Time dropped |
|---|---|---|---|
| 1× | 10 s | 10.01 s | 0 s |
| 5× | 50 s | 10.01 s | 0 s |
| 10× | 100 s | 10.01 s | 0 s |
| Unpaced | 7200 s | 1.80–1.82 s (3 runs) | – |

This is the plant alone. The twin, database writes and clients will add to it. It is a measurement on one host, not a guarantee.

### Not verified

- The GitHub Actions workflow has not run, because the repository has no remote. Its commands pass locally on Windows. Nothing has run on Linux.
- Nothing from later milestones: the twin, databases, API, Unity and AI.
