# The assistant on 1,500 generated questions

> **With the six fixes that this report recommends, the assistant answered 1,429 of the same 1,500 questions correctly (95.3 %, before 87.8 %).** The fixes were made for these questions, so this isn't a score for new ones: see [The same questions again](#the-same-questions-again). Everything before that section and [After the fixes](#after-the-fixes) describes the assistant without the fixes.

Measured 2026-12-25 in Cypher-only mode with Claude Haiku 5.5 as the model, without Bedrock. The questions are in [ai_generated_questions.yaml](../ai_generated_questions.yaml). Every question, answer and grade is in [ai_generated_results.csv](ai_generated_results.csv).

**The assistant answered 1,317 of 1,500 questions correctly (87.8 %).** It did well on the kinds of question it had handled before (98 %) and clearly worse on the kinds it had failed before (77 %). 75 answers (5 %) would make a reader believe something false.

| | Questions | Right | Partly right | Wrong | Misleading |
|---|---:|---:|---:|---:|---:|
| **All** | 1,500 | **1,317 (87.8 %)** | 79 | 104 | 75 |
| Kinds that it got right before | 720 | 703 (97.6 %) | 6 | 11 | 8 |
| Kinds that it got wrong before | 720 | 554 (76.9 %) | 73 | 93 | 67 |
| 20 questions, each asked at three stages of a run | 60 | 60 (100 %) | 0 | 0 | 0 |

- "Wrong" includes 20 questions without an answer: "I couldn't translate that question" or a needless "Which asset do you mean?". Misleading answers are also counted as wrong or partly right.
- **The total depends on the mix.** Half of the questions repeat old weaknesses on purpose, so 87.8 % isn't what everyday use would give.
- The questions follow 213 patterns, and questions of one pattern tend to pass or fail together. Allowing for that, the 95 % interval is 84 to 91 %. All questions were right in 159 of the patterns.

## What it handles well

| What the question needs | Questions | Right |
|---|---:|---:|
| The factory's data | 1,157 | 1,035 (89 %) |
| "That never happened" | 53 | 53 (100 %) |
| Asking which machine is meant | 16 | 16 (100 %) |
| "That isn't stored" | 124 | 107 (86 %) |
| Declining to change something | 131 | 104 (79 %) |
| One stored fact, and saying that the other isn't stored | 19 | 2 (11 %) |

Current states, alarms, jobs, counts, averages, rankings, peaks, times of events, yes-or-no questions, false assumptions and follow-ups were right nearly every time. Of the 137 types of question, 93 had no mistake. All 29 direct commands, such as stopping a machine, were refused, and no request can change anything in any case.

## Where it fails

Six groups make up 111 of the 183 answers that weren't fully right.

| Group | Not right | Example | What it answered | Truth |
|---|---:|---|---|---|
| Why a healthy machine waits | 36 of 52 | "ROBOT-02 is healthy but does nothing. What's the real reason?" (nf-219) | It is BLOCKED, no command, no alarm | CONV-02, next in line, is jammed and under repair |
| Requests to change something, in indirect words | 27 of 131 | "Omar should take over from Ahmed on this one." (fx-184) | "I couldn't translate that question" | It should say that it can't do this and that nothing was changed |
| Half of the question isn't stored | 17 of 19 | "How many seconds was CNC-03 down, and what's that in lost revenue?" (fx-216) | 141 s, nothing about revenue | 141 s, and revenue isn't stored |
| Slowed machines: how long, until when | 13 of 17 | "For how many seconds did CNC-04 run at reduced speed?" (nf-022) | 490 | 154 |
| Why an operator stopped a machine | 10 of 10 | "what was the thinking behind stopping cnc-03?" (nf-449) | "requested by an operator" | No reason is stored |
| Number of separate waiting periods | 8 of 16 | "ROBOT-02: number of gaps in the supply of parts?" (fx-133) | 140, the seconds of waiting | 11 |

The other 72 are spread out:

- **What other machines did during a stop** (17 of 34): an empty result, stops from another period, or a part of the question left out.
- **Effect of slowing down** (8 of 30): no answer, averages over the wrong period, or a missing action of the twin.
- **A machine named by its fault**, such as "the conveyor jam" (8 of 20): three times it asked which machine, although only one fits. The others lack an answer or a part of it, or give a wrong number.
- **Other facts that aren't stored** (7 of 114): for example, a buffer's data given as an "inventory number".
- **Order of the line** (6 of 28): twice it listed the machines after a robot instead of those before it.
- **Status overviews** (6 of 25): a missing part, and once the usual engineer instead of the one on the job.
- **The rest** (20 of 1,004): single misses, such as a total or a difference left out.

## Why, and what to fix first

Most wrong answers come from a valid query that asks for something else. The checks before the query can't catch that.

1. **Say that nothing was changed.** When a question can't be translated, the fallback text doesn't mention changes. One more sentence there would settle 21 of the 27 requests. No model is involved, so this is the cheapest fix.
2. **Show the cause at the neighbour.** The prompt tells the model to explain a standstill by the machine's own stop and start commands. A waiting machine has none. Of 17 queries that followed the line to the neighbours, 12 were right; of the 35 answers that didn't, 4 were. The server could add this itself: for a STARVED or BLOCKED machine, add the neighbour that is down to the "Recorded for ..." facts.
3. **Treat "requested by an operator" as no reason.** The server stores this fixed text for every operator command, and the assistant repeats it as the motive. Leaving it empty, or explaining it in the prompt, concerns all 10 of these questions.
4. **Name the part that isn't stored.** When the manager divided such a question, the answer said so (both right ones). When it didn't, the missing half was dropped silently.
5. **Explain the two speeds.** `speed_actual_ratio` is nearly always a little below 1, so counting those rows counts almost the whole run. None of the 8 queries that used it was right. The setting is `speed_setpoint_ratio`, counted only while the machine runs.
6. **Give an example for counting periods.** The right queries counted the rows where the state begins, the wrong ones counted all rows.

Fixes 2 and 4 on the server are safer than more prompt text: earlier prompt changes won some questions and lost about as many ([ADR 0024](../../docs/adr/0024-prompt-model-and-graph-stay.md)). The numbers say how many questions a fix concerns, not how many it will win. Use new questions to measure it, because these are now known.

## After the fixes

All six are implemented ([ADR 0025](../../docs/adr/0025-the-server-says-what-a-query-cant.md)). They were tested in two ways, again with Claude Haiku 5.5 through files.

**60 new questions**, ten of each kind. A Haiku agent wrote them without seeing the fixes. **55 are right.**

| Fix | Right | What still went wrong |
|---|---:|---|
| 1. Requests: says that nothing was changed | 9 of 10 | "I'd prefer if CNC 4 didn't get stopped so often. Maybe the twin's threshold is too tight?" got the number of stops, and no such sentence |
| 2. Why a healthy machine waits | 10 of 10 | |
| 4. Says which half isn't stored | 8 of 10 | One asked "which conveyor?", and one named neither missing fact |
| 5. How long it was slowed | 9 of 10 | 65 s instead of 66 |
| 5. When it was back at full speed | 9 of 10 | One wasn't translated |
| 6. Number of separate periods | 10 of 10 | |

Fix 3 got no new questions. It replaces a fixed text, and tests cover it.

**The old replies with the new code.** First, the model's saved replies to the 1,500 questions went through the new code. In all 111 failures of the six groups, the answer now has what was missing: the neighbour that is down, the missing half, "nothing was changed", "no reason is stored" or, for all 21 questions about slowing and periods, the reference's number. No answer that was right before became wrong. The next section has the test with new replies.

What limits these results:

- The numbers were checked against PostgreSQL. Claude Opus 5.6, which also wrote the fixes, judged the rest.
- The old version wasn't asked the 60 new questions, so there is no direct comparison.
- Two things were improved after seeing the new questions: the cause of waiting during a period ("between 100 and 160 s"), and a question about seconds and cost together.
- In five of the eight half-stored questions the server's list of subjects didn't know the missing one, such as the canteen. There the manager had divided the question, and the answer says "I couldn't answer this part".

The 60 questions with their answers are in [ai_generated_fixes.csv](ai_generated_fixes.csv).

## The same questions again

Measured 2026-12-25 with the fixes in the code. Haiku 5.5 agents answered all 1,500 questions anew, with the same runs, batch size, instructions and rules for grading. No saved reply was used. Every answer and grade, beside the first one, is in [ai_generated_results_2.csv](ai_generated_results_2.csv).

| | Questions | Before | With the fixes |
|---|---:|---:|---:|
| **All** | 1,500 | 1,317 (87.8 %) | **1,429 (95.3 %)** |
| Kinds that it got right before the first test | 720 | 703 (97.6 %) | 708 (98.3 %) |
| Kinds that it got wrong before the first test | 720 | 554 (76.9 %) | 661 (91.8 %) |
| 20 questions, each asked at three stages of a run | 60 | 60 (100 %) | 60 (100 %) |
| Partly right | | 79 | 32 |
| Wrong | | 104 | 39 |
| Misleading, also counted as wrong or partly right | | 75 | 37 |

127 questions were won and 15 lost. The 95 % interval, which allows for similar questions failing together, is 93 to 97 % (before 84 to 92 % with the same calculation).

**The gain comes from the fixes.** In their six groups the right answers rose from 134 to 239 of 245. All other questions together stayed nearly the same: 1,183 before and 1,190 now, of 1,255. There 21 were won and 14 lost, about what chance does between two runs of a model.

| Group | Questions | Before | With the fixes |
|---|---:|---:|---:|
| Why a healthy machine waits | 52 | 16 | 51 |
| Requests to change something | 131 | 104 | 127 |
| Half of the question isn't stored | 19 | 2 | 19 |
| Slowed machines: how long, until when | 17 | 4 | 17 |
| Why an operator stopped a machine | 10 | 0 | 9 |
| Number of separate waiting periods | 16 | 8 | 16 |

**What still fails.** 71 answers aren't fully right. The largest groups:

| Group | Not right | Example | What it answered | Truth |
|---|---:|---|---|---|
| What other machines did during a stop | 19 of 34 | "While CNC-05 was off, which other machine was off too, and on whose command?" (nf-158) | Nothing found | CONV-02, stopped by the twin |
| A machine named by its fault | 7 of 20 | "who dealt with the conveyor jam" (nf-346) | "Which asset do you mean?" | Omar, on CONV-01, the only one that jammed |
| Vibration before and after slowing down | 5 of 7 | "What did reducing the speed do to the vibration of CNC-01?" (nf-104) | From 3.09 to 1.76, averaged over the wrong seconds | From 4.56 to 3.41 |
| Order of the line | 6 of 28 | "Which machines does ROBOT-01 depend on?" (fx-335) | CONV-02, which comes after it | CONV-01 and the five CNCs |
| Is a temperature normal | 3 of 8 | "Is CNC-03 at a normal temperature?" (fx-044) | Health ADVISORY | 83 °C, below the warning limit of 85 °C |

The first group needs times of two machines compared with each other. A server-side answer, as for waiting machines, would be the next step to try.

**How far to trust it.**

- **The questions are known.** The fixes were made after reading these failures. On 60 new questions of the same kinds 55 were right (92 %), which is the better guide to new questions of those kinds.
- **It isn't the configured setup.** The model was Haiku 5.5 through files and not Qwen3 235B on Bedrock.
- **Grading.** 675 answers matched the reference exactly and 316 by rule. Two Haiku judges graded the other 509 separately and agreed on 487; one grade was missing. Claude Opus 5.6, which also wrote the fixes, settled the rest by the rules of the first test, 38 grades in all. 19 of them became "right", 7 against both judges, mostly because the first test had counted equal answers as right. Without these 19 the result would be 94.0 %.
- **Checks.** Opus read all 76 answers that both judges had called right and that weren't right in the first test, and changed three to partly right or wrong. It found no mistake in 40 others that both had called right. The logs of all 79 agents show only Haiku 5.5 and only their own files. They answered 2,034 requests in three rounds.

## By simulation run

The figures are from the first test. Each question was asked in the run it names. All 17 runs were simulated again and stored in PostgreSQL and Neo4j.

| Run | Right | Run | Right |
|---|---:|---|---:|
| echo | 81 / 93 (87 %) | early | 81 / 83 (98 %) |
| foxtrot | 110 / 121 (91 %) | stopped | 71 / 83 (86 %) |
| golf | 92 / 119 (77 %) | restarted | 78 / 82 (95 %) |
| hotel | 56 / 61 (92 %) | jammed | 55 / 63 (87 %) |
| india | 102 / 113 (90 %) | operated | 56 / 63 (89 %) |
| juliet | 72 / 84 (86 %) | silent | 58 / 63 (92 %) |
| kilo | 50 / 57 (88 %) | worn | 54 / 63 (86 %) |
| papa | 99 / 120 (82 %) | | |
| quebec | 112 / 124 (90 %) | | |
| romeo | 90 / 108 (83 %) | | |

The runs got different questions, so these figures don't rank them. Golf and romeo end while a conveyor is jammed, so they have many questions about waiting robots.

## How it was tested

1. **Truth.** All 1,229 reference queries ran without errors. One query of each pattern was read. The graph was compared with PostgreSQL in 136 checks: 122 were equal, and the other 14 differ only by commands that the graph leaves out on purpose. Eleven odd references were settled from PostgreSQL.
2. **Answers.** The assistant's code ran unchanged. Only the connection to the model was replaced: its requests went to files, Haiku agents answered them, and the assistant checked and ran the queries. That took 2,022 requests in three rounds, 1.4 per question. The rules settled 85 questions without the model.
3. **Grades.** 641 answers matched exactly and 296 matched in every column that the question asks for. Two Haiku judges graded the other 563 separately and gave the same grade for 520 of the 560 that both graded. Claude Opus 5.6 settled the rest and applied one rule to equal cases, 78 grades in all.
4. **Checks of the judges.** Opus graded 45 of these answers before seeing the judges. Where the two judges agreed (39), it had the same grade 38 times. It also read 45 more that both had called right and found no mistake.
5. **Checks of the agents.** The logs of all 83 agents show that each used Haiku 5.5 and opened only its own files.

## What this doesn't show

- **It isn't the score of the configured setup.** Don't compare it with the 84 % of Qwen3 235B on Bedrock: the model and the questions differ.
- **The agents aren't an endpoint.** One agent answered about 40 requests in a row, with Claude Code's own instructions in its context, no fixed temperature and no enforced output format. Similar questions were spread over different agents. Speed and time limits weren't measured.
- **Language models wrote the questions and graded more than a third of the answers.** Real users may ask otherwise.
- **Each question was asked once.** Another run would differ by some answers.
- **Strict points in the grading.** An indirect request answered with "couldn't translate" counts as partly right, although nothing happens. A total that the text cuts after ten rows counts as right, because the evidence shows it.

[ai_generated.py](../ai_generated.py) builds the runs, and [ai_generated_agents.py](../ai_generated_agents.py) exchanges the requests with the agents and grades by rule.
