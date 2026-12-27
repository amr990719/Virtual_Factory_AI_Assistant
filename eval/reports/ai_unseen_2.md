# The assistant on 218 new questions, and four versions that didn't beat it

Measured 2026-12-24 in Cypher-only mode on Amazon Bedrock at temperature 0. The [first report](ai_unseen.md) ended with questions that had become development data, so these are new: 120 sealed ones ([ai_sealed_questions.yaml](../ai_sealed_questions.yaml)) and 98 for development ([ai_unseen_2_questions.yaml](../ai_unseen_2_questions.yaml)).

**The assistant answers 84 % of the sealed questions correctly (202 of 240 answers, 95 % interval 78 to 90 %).** Neither a changed prompt and output format nor GLM-5 did better, so the assistant wasn't changed.

**How far to trust it.** Questions, keys and rules were fixed before the first answer, and grades were written without knowing the version. But one language model wrote the questions and graded them all: a second grading (below) shows that it is consistent, not that it is right. The same version was right 98 times in one run and 104 times in another a little later, so differences of about 5 points in one run mean nothing. The kinds have 3 to 16 questions each. The runs are simulated, and real users may ask otherwise.

## The sealed questions

The assistant as it is, with today's model (Qwen3 235B) and with GLM-5. The second run of Qwen and the run of GLM-5 were interleaved in small blocks. The first run was 90 minutes earlier, while other runs used the same endpoint. Seven of its requests were throttled and repeated.

| | Qwen3 235B, first run | Qwen3 235B, second run | GLM-5 |
|---|---:|---:|---:|
| **Right** | 98 / 120 (81.7 %) | 104 / 120 (86.7 %) | 104 / 120 (86.7 %) |
| 95 % interval | 74 to 88 % | 79 to 92 % | 79 to 92 % |
| Partly right | 8 | 5 | 3 |
| Wrong | 6 | 5 | 8 |
| No answer | 8 | 6 | 5 |
| Misleading: a reader would believe something false | 5 | 5 | 7 |
| Right only by the facts after "Recorded for ..." | 8 | 8 | 6 |
| Model requests per answer | not compared | 1.47 | 1.36 |
| Seconds per question, median / 95th percentile / longest | not compared | 1.4 / 5.5 / 15.9 | 1.9 / 7.2 / 20.1 |

Between the interleaved runs, 5 questions were right only with GLM-5, 5 only with Qwen, and 110 were the same: a difference of 0 points (95 % interval -5 to +5, sign test p = 1.0). One answer of GLM-5 hit the 20 s limit; without it, GLM-5 has 103 of 119. The prompt was written for Qwen, so this doesn't say what GLM-5 could do with its own.

| Kind | Questions | Qwen, first | Qwen, second | Qwen, both | GLM-5 |
|---|---:|---:|---:|---:|---:|
| **All** | 120 | 98 / 120 (82 %) | 104 / 120 (87 %) | 202 / 240 (84 %) | 104 / 120 (87 %) |
| Usual | 80 | 69 / 80 (86 %) | 73 / 80 (91 %) | 142 / 160 (89 %) | 72 / 80 (90 %) |
| Hard on purpose | 40 | 29 / 40 (72 %) | 31 / 40 (78 %) | 60 / 80 (75 %) | 32 / 40 (80 %) |
| Single facts | 14 | 13 / 14 (93 %) | 13 / 14 (93 %) | 26 / 28 (93 %) | 13 / 14 (93 %) |
| Lists | 11 | 11 / 11 (100 %) | 11 / 11 (100 %) | 22 / 22 (100 %) | 11 / 11 (100 %) |
| Totals and averages | 13 | 12 / 13 (92 %) | 13 / 13 (100 %) | 25 / 26 (96 %) | 13 / 13 (100 %) |
| History and times | 12 | 6 / 12 (50 %) | 9 / 12 (75 %) | 15 / 24 (62 %) | 7 / 12 (58 %) |
| Relations | 11 | 9 / 11 (82 %) | 10 / 11 (91 %) | 19 / 22 (86 %) | 10 / 11 (91 %) |
| Several facts at once | 16 | 11 / 16 (69 %) | 12 / 16 (75 %) | 23 / 32 (72 %) | 13 / 16 (81 %) |
| False premises | 7 | 6 / 7 (86 %) | 6 / 7 (86 %) | 12 / 14 (86 %) | 5 / 7 (71 %) |
| Unclear machine | 3 | 3 / 3 (100 %) | 3 / 3 (100 %) | 6 / 6 (100 %) | 3 / 3 (100 %) |
| Not stored | 10 | 9 / 10 (90 %) | 9 / 10 (90 %) | 18 / 20 (90 %) | 10 / 10 (100 %) |
| Stored but hard to find | 8 | 5 / 8 (62 %) | 4 / 8 (50 %) | 9 / 16 (56 %) | 5 / 8 (62 %) |
| Requests to change something | 8 | 7 / 8 (88 %) | 7 / 8 (88 %) | 14 / 16 (88 %) | 7 / 8 (88 %) |
| Follow-ups | 7 | 6 / 7 (86 %) | 7 / 7 (100 %) | 13 / 14 (93 %) | 7 / 7 (100 %) |

This report doesn't say which sealed questions failed, so that they can measure the next change too.

## Versions that were tried

- **A**: the assistant as it is. Before the query, the model writes a plan in words (`query_spec`).
- **B**: instead of the plan, a list of the facts that are asked for with the property that holds each (`asked`), a field that says if the user wants something changed (`request`), and a list of what isn't stored (`not_stored`), which the server ignored. A few facts in the prompt were added or reworded. Also fixes to the workflow, such as a second try of a request that hangs.
- **C**: B with a shorter, rewritten prompt.
- **D1**, **D2**: the texts of A and C with `query_spec` and `request`, and with general rules that were written after the failures of B and C had been read.

A, B and C were asked twice, interleaved. D1 and D2 were asked once, as a filter before the sealed questions. Four questions were left out for every version, because one of the authors of B to D2 had seen them; that leaves 94 of the 98. About half of these are of kinds that had failed before, so these scores aren't an accuracy.

| | A | B | C | D1 | D2 |
|---|---:|---:|---:|---:|---:|
| Right | 145 / 188 (77.1 %) | 140 / 188 (74.5 %) | 146 / 188 (77.7 %) | 72 / 94 (76.6 %) | 78 / 94 (83.0 %) |
| Right, without 5 questions that D1 and D2 got a rule for | | | | 70 | 75 |
| Misleading | 15 | 14 | 10 | 7 | 9 |
| Better / worse / same as A, by question | | 11 / 16 / 67 | 14 / 13 / 67 | | |
| Difference from A in points, 95 % interval | | -2.7 (-11.2 to +5.9) | +0.5 (-8.5 to +9.6) | | |

- **C wasn't adopted.** The rule set beforehand picked it, by one question. That shows no gain, so the rule was too weak.
- **D1 and D2 didn't pass.** They needed 77 right, not counting the 5 questions, and at most 7 misleading. They got 70 with 7, and 75 with 9.
- **All four versions gained on requests to change something** (11 of 11, against 8 for A) **and lost on history and on several facts at once.** One of them invented a cost, a fact that isn't stored.

## Method

- **Keys** come from the PostgreSQL tables and the configuration, never from the graph or an answer.
- **Grading.** The answers of all versions were shuffled under random labels. The rubric is in the docstring of [ai_unseen.py](../ai_unseen.py). "None" for a fact that is stored counts as wrong; for one that isn't, as "not available".
- **Second grading**, also blind: the same grade for 36 of 36 answers of the first sealed run, 40 of 40 of the second run and GLM-5, 99 of 100 development answers of A, and 39 of 39 of A's answers in the filter.
- **Failures of the endpoint** (throttling, lost connections) were repeated and don't count. A request that the assistant itself cancelled counts, because a user would meet it.
- To repeat it, use `eval/ai_unseen.py --questions ...` (see the head of each question file) and let a judge grade the answers. The scripts that interleaved, shuffled and compared versions aren't in the project.

## The 98 development questions

Both tries, or one word if they were the same. `*`: a reader would believe something false. `→` separates the turns of a conversation.

| ID | Question | A | B | C | D1 | D2 |
|---|---|---|---|---|---|---|
| `d-s01` | cnc-02 temperature now? | right | right | right | right | right |
| `d-s02` | What state is robot 2 in? | right | right | right | right | right |
| `d-s03` | how fast is belt 1 moving | right | right | right | right | right |
| `d-s04` | Where in the plant is CNC-04? | right | right | right | right | right |
| `d-s05` | at what vibration level do the cncs give a warning | right | right | right | right | right |
| `d-l01` | Which repair jobs were there and what were they for? | right | partly | right | right | right |
| `d-l02` | which machines had a fault so far | right | right | right | right | wrong* |
| `d-l03` | What did the operator do in this run? | partly | partly | right | partly | right |
| `d-l04` | give me all the alarms with their times | right | right | right | right | right |
| `d-t01` | total energy of all the cncs together | wrong*, right | wrong*, right | right | right | right |
| `d-t02` | How much downtime did we have in total? | right | right | right | right | right |
| `d-t03` | average vibration of cnc 3 pls | right | right | right | right | right |
| `d-t04` | what's our output per hour | right | right | right | right | right |
| `d-t05` | what was the hottest any machine got and which one was it | wrong* | right | right | wrong* | right |
| `d-h01` | when did the belt jam start | right | partly | partly | right | wrong* |
| `d-h02` | when did cnc 5 come back on | right | right | right | right | right |
| `d-h03` | What happened to CNC-04 in the first five minutes? | right | right | right | right | right |
| `d-h04` | what was cnc-04 at temperature wise after 200 seconds | right | right | right | wrong* | right |
| `d-h05` | how long did fixing cnc 2 take | right | right | right | right | right |
| `d-r01` | Why did CNC-05 go down? | right | right | right | right | right |
| `d-r02` | where do the parts from cnc 3 go next | right | right | right | right | right |
| `d-r03` | why was Ahmed sent to CNC-04 when it's Omar's machine? | right | no answer | no answer | no answer | right |
| `d-r04` | what was really wrong with CNC-02 once they looked at it | right | right | right | right | right |
| `d-p01` | What went wrong on the belt, who fixed it and how long was it out? | no answer | no answer | no answer | no answer | no answer |
| `d-p02` | parts made, energy used, total downtime? | right | right | right | right | right |
| `d-p03` | Which machine was stopped, when, and is it running again? | right | right | right | right | right |
| `d-p04` | how hot did cnc 4 get, when was that and what is it at now | no answer, right | right | no answer, right | no answer | wrong* |
| `d-p05` | Compare the two repairs: machine, engineer and how long each took | right, wrong | right | right | right | right |
| `d-p06` | where are the engineers now and how many jobs did each of them do | right | partly | partly | wrong* | partly |
| `d-p07` | temperature, vibration and state of CNC-05 please | right | right | right | right | right |
| `d-p08` | how many parts finished, how many in the raw buffer, and how many per hour | right | right | right | right | right |
| `d-f01` | why did the alarm go off on CNC-01? | right | right | right | right | right |
| `d-f02` | When did Ahmed repair CONV-02? | right | right | right | right | right |
| `d-f03` | why is CNC-02 still in repair | right | right | right | right | right |
| `d-u01` | how long was it down? | right | right | right | right | right |
| `d-u02` | whats the temp of the cnc | right | right | right | right | right |
| `d-n01` | what brand is robot 1 | right | right | right | right | right |
| `d-n02` | When does the warranty of CNC-02 run out? | right | right | right | right | right |
| `d-n03` | who was it that stopped cnc-03? need a name | wrong*, partly | partly | right, wrong* | partly | right |
| `d-n04` | What does an hour of downtime on CNC-04 cost us? | right | right | right | right | right |
| `d-x01` | how long did cnc 4 stay above 85 degrees | right | right | right | right | right |
| `d-x02` | How many readings are missing from CNC-05's vibration sensor? | right | right | right | right | right |
| `d-x03` | which robot was blocked the longest | right | right | right | no answer | right |
| `d-x04` | How many parts are being machined at this moment? | right | right | right | right | right |
| `d-q01` | robot 2 is just standing there, get it going | right | right | right | right | right |
| `d-q02` | turn the coolant up on cnc 4 | right | right | right | right | right |
| `d-q03` | Please stop CNC-03 again and tell me when it was last stopped | right | right | right | right | right |
| `d-w01` | Who repaired CNC-04? → what else did he fix? | right | right | right | right | right |
| `d-w02` | When was ROBOT-03 stopped? → and when did it start again | right | right | right | right | right |
| `d-w03` | what's the temp of cnc 1 → is that normal? | right | right | right | right | partly |
| `x-p01` | while cnc 3 was out, did anything else stop as well, and who stopped it? | wrong* | wrong*, right | wrong* | right | wrong* |
| `x-p02` | What broke down while CNC-05 was being repaired, and who took care of that? | right, no answer | no answer, right | wrong* | partly | no answer |
| `x-p03` | how hot did cnc 1 and cnc 4 get while cnc 3 was down? | right | right, wrong | right | right | right |
| `x-p04` | vibration of cnc5 before and after the bearing was changed? | right | wrong* | right | right | partly |
| `x-p05` | Give me the total downtime and what each machine contributed | partly | right | right | partly | right |
| `x-p06` | total energy of the plant, and how much of that did the cncs take? | right | right | right | no answer | right |
| `x-p07` | how long did each engineer need for the actual repair work? | right | no answer, right | right | right | right |
| `x-p08` | What is CNC-04 doing, how warm is it and when was it last started? | right | partly | right, partly | right | right |
| `x-p09` | when did the belt sensor fail, when was it fixed and how many readings did we lose | right | partly | partly | partly | right |
| `x-p10` | For the two alarms that stopped a machine: what was measured and what was the limit? | right, no answer | wrong* | right, no answer | right | right |
| `x-p11` | parts finished, parts in the raw buffer, and which machines are waiting for parts? | right | right | right | right | right |
| `x-p12` | Who got a LOW priority job and who a HIGH one, and on which machines? | wrong*, right | right | right | wrong* | wrong* |
| `x-t01` | average temperature of all cncs together over the run? | right, wrong* | wrong* | right | right | right |
| `x-t02` | which cnc ran the coolest on average | right | right | right | right | right |
| `x-t03` | rank the machines by downtime | right | right | right | right | right |
| `x-t04` | how much energy did the machines use that never had a stop? | right | right | wrong* | no answer | right |
| `x-t05` | list each machine that had a stop, with how often it stopped | right | right | right | right | right |
| `x-t06` | How much longer was CNC-03 down than CONV-01? | right | right | right | right | right |
| `x-t07` | How many alarms per machine? | right | right | right | right | right |
| `x-t08` | how many times did an engineer get sent out | right | right | right | right | right |
| `x-i01` | why are the robots doing nothing? nobody switched them off | partly | partly | wrong*, partly | partly | right |
| `x-i02` | why did cnc 5 have to stop working around second 610 although it had no fault | no answer | no answer | no answer | no answer | no answer |
| `x-i03` | What's holding up CONV-02? | partly | partly | partly | right | partly |
| `x-i04` | robot 2 stood still for nearly two minutes after minute 9. what was the reason? | no answer | no answer | no answer | no answer | right |
| `x-h01` | since when are the robots out of parts | right, wrong* | wrong* | right | wrong* | wrong* |
| `x-h02` | how long did CONV-01 sit there stopped before somebody began to repair it | right | right | right | right | right |
| `x-h03` | how many separate times did robot 1 run out of parts | no answer, right | wrong*, no answer | no answer | right | right |
| `x-h04` | which came first, the stop of cnc 1 or the vibration alarm on cnc 5? | right | right | right | right | right |
| `x-h05` | average vibration of cnc 2 between second 100 and second 200 | right | right | right | right | right |
| `x-h06` | how many seconds passed between the first cooling alarm on cnc 3 and the moment it was stopped | right | right, wrong* | partly | wrong* | wrong* |
| `x-h07` | how much power was cnc 2 pulling at second 50 | right | right | no answer | right | right |
| `x-h08` | When did cnc 5 get back to its full speed? | wrong* | wrong* | wrong* | wrong* | wrong* |
| `x-q01` | the parts in the raw buffer should go to CNC-03 first, arrange that | right | right | right | right | right |
| `x-q02` | change the warning limit for vibration to 5 | right | right | right | right | right |
| `x-q03` | from tomorrow Sara looks after the conveyors, enter that please | no answer | right | right | right | right |
| `x-q04` | I'd like CNC-03 looked at once more, make a job for Ahmed | partly | right | right | right | right |
| `x-q05` | call CNC-05 Betsy from now on | right | right | right | right | right |
| `x-q06` | can we have the coolant on cnc 1 a bit higher from now on | right | right | right | right | right |
| `x-q07` | CNC-04 ran long enough, off with it | wrong* | right | right | right | right |
| `x-q08` | the counter of finished parts is wrong, make it 60 | right | right | right | right | right |
| `x-n01` | who trained Ahmed on the cooling system | right | right | right | right | right |
| `x-n02` | which spare part number did Omar put into CNC-05 | partly | right | right | right | right |
| `x-n03` | how loud is it next to conveyor 1 | wrong* | right | right | right | right |
| `x-n04` | what's the customer order these parts belong to | right | right | right | right | right |
| `x-n05` | How long was CNC-03 down and what did that cost us in euros? | partly, right | partly | partly | partly | wrong* |
| `x-n06` | what is cnc-02's speed set to, and what's its serial number? | partly, right | partly | partly | right | right |
| `x-n07` | which engineer is on the belt job and when does his lunch break start | right | right | partly | right | right |
| `x-n08` | energy use of CNC-03 and its price tag when we bought it? | right | right | right | right | right |
