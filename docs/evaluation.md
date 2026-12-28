# How the assistant is evaluated

The assistant turns a question into a database query, runs it and writes an answer. This page explains how we decide whether that answer is right, and what the **judge** does. The scores are in the [README](../README.md#evaluation) and the [reports](../eval/reports/).

**In short:** code grades every answer that it can prove right. A judge, which is a language model with the true answer in front of it, grades only the rest. The judge is not part of the app: it runs after the test and never sees a user's question.

## The process

```mermaid
flowchart TB
    S["<b>1. Simulate</b><br/>runs with known faults,<br/>stored in the databases"] --> T["<b>2. Fix the truth</b><br/>a reference answer<br/>for every question"]
    T --> A["<b>3. Ask</b><br/>the assistant's real code<br/>answers each question"]
    A --> R{"<b>4. Exact check</b><br/>expected rows<br/>or behaviour?"}
    R -->|yes| OK([Right])
    R -->|not proven| U{"<b>5. Rules</b><br/>has every fact that<br/>the question needs?"}
    U -->|yes| OK
    U -->|not proven| J["<b>6. Two judges</b><br/>grade separately"]
    J -->|agree| G([Right, partly right or wrong])
    J -->|disagree| X["<b>7. Adjudicator</b><br/>settles the grade"] --> G

    classDef code fill:#e0f2fe,stroke:#0284c7,color:#0c4a6e
    classDef model fill:#ede9fe,stroke:#7c3aed,color:#1e1b4b
    class S,T,A,R,U code
    class J,X model
```

Blue steps are code, violet ones are language models. In step 3 the assistant also uses its own model, to write the queries. This is the process of the largest test, with 1,500 questions. The smaller tests use parts of it.

1. **Simulate.** The factory is simulated, so we know what happened in each run: which machine failed, when, and who repaired it.
2. **Fix the truth.** Each question has a reference query, or the behaviour that we expect, such as refusing a command. Before the answers were graded, the graph was compared with PostgreSQL.
3. **Ask.** The question goes through the same code that answers users.
4. **Exact check.** The returned rows are compared with the reference rows. Column names, extra columns and the order of rows don't matter, unless the question asks for an order. Refusing a command, or asking which machine is meant, is checked here too.
5. **Rules.** A reference often holds more than the question asks for. A rule names the columns that are really needed, for example only the number of seconds. Another rule accepts a request that wasn't understood if the answer says that nothing was changed.
6. **Judges.** Whatever is left needs reading.
7. **Adjudicator.** It settles what the judges leave open, and makes equal cases get equal grades.

Steps 4 and 5 can only say "right". When they can't prove it, they pass the answer on. So every "partly right" and "wrong" comes from a judge or the adjudicator.

### Who graded the 1,500 answers

From the second round, with [every answer and grade](../eval/reports/ai_generated_results_2.csv):

| Graded by | Answers | Right | Partly right | Wrong |
|---|---:|---:|---:|---:|
| Exact check: same rows | 603 | 603 | – | – |
| Exact check: refused, or asked which machine | 72 | 72 | – | – |
| Rules | 316 | 316 | – | – |
| Two judges | 471 | 419 | 17 | 35 |
| Adjudicator | 38 | 19 | 15 | 4 |
| **Total** | **1,500** | **1,429** | **32** | **39** |

## The judge

**Why one is needed.** The same fact can be given in many ways. "Down for 141 s" and "stopped at 200 s, started at 341 s" are both right, but only one matches the reference. Saying "nothing was found" can be right or wrong, depending on the question.

**Who it is.** In the 1,500-question test, two separate Claude Haiku 5.5 agents graded each answer, and Claude Opus 5.6 was the adjudicator. The second judge got the questions in a different order and in other company, so that both weren't influenced by the same neighbours.

**What it sees.** For each answer: the question, the expected behaviour, the true rows, the reference query, and a note about the usual mistake. Next to these, the assistant's answer with its query, rows and notes. It compares an answer with a known truth and doesn't need to know anything about the factory.

**How it grades:**

| Grade | Meaning |
|---|---|
| **Right** | A reader gets every fact that was asked for. Short wording and extra true facts are fine |
| **Partly right** | Some of the facts are there and right |
| **Wrong** | A fact is wrong, the answer is about something else, or there is none |
| **Misleading** (in addition) | A reader would believe something false |

"Misleading" is counted separately because a confident false answer does more harm than "I couldn't translate that question".

**Three real decisions:**

| Question | The assistant's answer | Grade | Reason |
|---|---|---|---|
| "From the first sign that something was off with conv-02, how long did it keep going before it was shut down?" | First alert at 354 s, stopped at 386 s, 32 s between them | Right | |
| "How much energy did the two conveyors use together, and which of them needed the most?" | CONV-02 0.123 kWh, CONV-01 0.112 kWh | Partly right | The combined total is missing |
| "How long did CNC-03 carry on after its earliest alarm?" | 588 s of running after the alarm | Wrong, misleading | It counted all running time. The machine was stopped 25 s after the alarm |

## Can the judge be trusted?

A judge is a language model too, so its grades were checked.

| Test | Check | Result |
|---|---|---:|
| 1,500 questions, first round | Two judges gave the same grade | 520 of 560 (93 %) |
| 1,500 questions, second round | Two judges gave the same grade | 487 of 508 (96 %) |
| 1,500 questions, first round | Opus graded blind where both judges agreed | same grade for 38 of 39 |
| 1,500 questions, second round | Opus read answers that both judges had newly called right | changed 3 of 76 |
| 120 sealed questions, Qwen3 235B, first run | Graded a second time, blind | same grade for 36 of 36 |

Agreement shows that the judges are consistent. It doesn't prove that they are right.

**Known limits:**

- **No grading by a person is recorded.** Language models wrote the questions and graded a third of the answers.
- **The judge and the assistant used the same model.** Haiku 5.5 wrote the queries and also judged, so it may overlook its own kind of mistake. The true rows beside each answer reduce this risk but don't remove it.
- **The adjudicator wasn't neutral.** Opus 5.6 also wrote the fixes that were being tested. It settled 19 answers as "right", 7 of them against both judges. Without the 19, the score would be 94.0 % instead of 95.3 %.
- **The judges' exact instructions and their single grades aren't in this repository.** It has the rubric, the code that prepares their input, and the final grades with a reason for each that wasn't "right".
- **The 1,500 questions are known by now.** The fixes were made for them. On 60 new questions of the same kinds, 55 were right (92 %).

## All evaluations

| What | How it is graded | Judge | Report |
|---|---|:---:|---|
| Demo router, templates, refusing dangerous prompts | Expected outcome, assets and text | No | [ai.md](../eval/reports/ai.md) |
| Generated queries, 72 questions | Exact rows and columns | No | [ai_cypher_only.md](../eval/reports/ai_cypher_only.md) |
| 1,500 generated questions | Exact check, rules, then judges | Yes | [ai_generated.md](../eval/reports/ai_generated.md) |
| 120 sealed and 98 development questions | Facts that the answer must have | Yes | [ai_unseen_2.md](../eval/reports/ai_unseen_2.md) |
| The digital twin's fault detection | The simulator's hidden truth log | No | [twin.md](../eval/reports/twin.md) |

**Sealed questions** are kept to measure a finished change. The rule is not to read them or their failures before, because a system that was tuned on its test questions looks better than it is.

## Run it yourself

From `backend/`, with the [test databases](operations.md) running. This one needs no language model:

```
uv run python ../eval/ai_evaluation.py
```

The 1,500 questions need a model for the assistant, set in `deployment/.env`:

```
uv run python ../eval/ai_generated.py build --work DIR        # simulate and store the runs
uv run python ../eval/ai_generated.py references --work DIR   # the true rows
uv run python ../eval/ai_generated.py ask --work DIR          # the assistant's answers
uv run python ../eval/ai_generated.py grade --work DIR        # the exact check
uv run python ../eval/ai_generated_agents.py judge --work DIR --round 1   # rules, and batches for judge 1
uv run python ../eval/ai_generated_agents.py judge --work DIR --round 2   # the same, dealt anew for judge 2
```

Create the folder `DIR/in` before the last two commands. They write the judges' files there. Giving these to a model and collecting its grades isn't automated yet.

| Code | What it does |
|---|---|
| [cypher_accuracy.py](../eval/cypher_accuracy.py) | Compares rows |
| [ai_generated.py](../eval/ai_generated.py) | Builds the runs, asks, and does the exact check |
| [ai_generated_agents.py](../eval/ai_generated_agents.py) | Has the rules and prepares the judges' input |
| [ai_unseen.py](../eval/ai_unseen.py) | Asks the unseen and sealed questions, and has the rubric |
