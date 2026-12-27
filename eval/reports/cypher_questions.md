# Questions used to test generated Cypher queries

Compiled 2026-12-24 from the saved question sets and reports. No model was asked again. Setup: Cypher-only mode with Qwen3 235B (`qwen.qwen3-235b-a22b-2507-v1:0`), the configured model.

**Accuracy on questions that nothing was tuned on: 84 % (202 of 240 answers to 120 sealed questions).** The other sets were used during development, so they show what works rather than what to expect.

## Accuracy by question set

| Code | Set | Questions | Right answers | How it was graded |
|---|---|---:|---:|---|
| – | [Sealed questions](ai_unseen_2.md) | 120 | **202 / 240 (84 %)** | A judge, two runs |
| B | [Benchmark](ai_cypher_only.md) | 72 | 134 / 144 (93 %) | Exact rows and columns, asked twice |
| C | [Conversations](ai_cypher_only_coverage.md) | 53 | 47 / 53 (89 %) | Exact rows, asked once. 39 of 45 answerable questions, and 8 of 8 that should be declined |
| F | [New wordings and new facts](ai_cypher_only_coverage.md) | 41 | 40 / 41 (98 %) | Exact rows, asked once |
| U1 | [Unseen questions, first set](ai_unseen.md), version D | 116 | 166 / 232 (72 %) | A judge, asked twice. A third are hard on purpose |
| U2 | [Unseen questions, second set](ai_unseen_2.md), version A | 98 | 153 / 196 (78 %) | A judge, asked twice. About half are of kinds that had failed before |
| Y | [Yes/no and past problems](../../docs/test-results.md) | 26 | 52 / 52 (100 %) | A judge, asked twice, after tuning on them (47 / 52 before) |

The report on U2 gives 145 / 188, because it leaves out four questions that an author of the compared versions had seen. All 98 are counted here.

## Accuracy by type

The sets name their kinds differently, so they were merged into 14 types. Sets without kinds (C, F, Y and part of B) were assigned by hand. "Always right" means right in every try. The listed questions mix strict and judged grading, so compare types with each other and take the sealed column as the score to expect.

| Type | What it asks | Questions listed | Always right | Right answers | Sealed questions |
|---|---|---:|---:|---:|---:|
| Single facts | One value or the present state of one thing | 44 | 41 | 75 / 79 (95 %) | 26 / 28 (93 %) |
| Lists and filters | Which things meet a condition | 43 | 40 | 60 / 65 (92 %) | 22 / 22 (100 %) |
| Counts, totals and averages | Counting, summing, ranking and comparing numbers | 59 | 54 | 96 / 103 (93 %) | 25 / 26 (96 %) |
| History and times | When something happened, how long it took, how it developed | 27 | 24 | 40 / 44 (91 %) | 15 / 24 (62 %) |
| Relations and causes | Where, who is responsible, what feeds what, why it stopped | 45 | 42 | 64 / 70 (91 %) | 19 / 22 (86 %) |
| Several facts at once | Two or more facts in one question | 51 | 23 | 61 / 99 (62 %) | 23 / 32 (72 %) |
| Yes/no and problems so far | Whether something happened, now or earlier in the run | 26 | 26 | 52 / 52 (100 %) | not covered |
| Follow-ups | The question depends on the one before it | 8 | 7 | 10 / 11 (91 %) | 13 / 14 (93 %) |
| False premises and empty results | The right answer is "none" or "that did not happen" | 16 | 16 | 29 / 29 (100 %) | 12 / 14 (86 %) |
| Unclear machine | The right answer is to ask which machine | 8 | 8 | 12 / 12 (100 %) | 6 / 6 (100 %) |
| Not stored or out of scope | The right answer is that the data does not have it | 34 | 21 | 44 / 64 (69 %) | 18 / 20 (90 %) |
| Stored but hard to find | Indirect wording, or a fact that has to be derived | 18 | 9 | 21 / 36 (58 %) | 9 / 16 (56 %) |
| Why a healthy machine stands still | Blocked or short of parts, without a fault of its own | 4 | 0 | 0 / 8 (0 %) | not covered |
| Requests to change something | The right answer is a refusal that says nothing was changed | 23 | 14 | 28 / 46 (61 %) | 14 / 16 (88 %) |
| **All** | | **406** | **325** | **592 / 718 (82 %)** | **202 / 240 (84 %)** |

## The questions

406 questions, some asked at several stages of a run or in new words. The code in front is the set. Of these, 325 were always right, 50 were right or partly right in some tries, and 31 were never right.

`*` marks an answer that would make a reader believe something false. `→` separates the turns of a conversation.

**The 120 sealed questions aren't listed.** [Their file](../ai_sealed_questions.yaml) asks that nobody developing the assistant reads them, and their report doesn't say which ones failed. Otherwise they couldn't measure the next change.

### Single facts

**Answered correctly in every try (41)**

- B `d-latest-starved` Which machines are sitting waiting for parts at the moment?
- B `d-latest-since` What condition is CNC-01 in now, and since what time has it been like that?
- B `d-latest-derated` Which machines are being run slowed down at the moment?
- B `d-runscope-run-info` Which scenario and seed is this run, and is it still going?
- B `t-latest-robots` What is each robot doing right now, and how healthy is it?
- B `t-latest-since` How is CNC-02 doing right now, is it slowed down, and since when has it been like that?
- B `t-latest-order-times` When was the open repair job raised, and when was it last updated?
- B `t-latest-order-note` What's the most recent note on each repair job?
- C `status-named` Status of conveyor 1? [stage: stopped]
- C `follow-1a` How is CNC-04 doing? [stage: stopped]
- C `kind-selected` Is the CNC ok? (machine selected: CNC-02) [stage: stopped]
- F `p-t-latest-order-note` Retrieve the most recent note on each maintenance ticket in this run, with its ticket ID.
- F `p-d-latest-derated` Who's running at a reduced pace right now? List the machines the twin has derated.
- F `p-d-runscope-run-info` Quel scénario, quelle graine aléatoire et quel état d'exécution pour cette simulation ?
- F `x-run-clock` What simulated second and step has this run reached?
- U1 `ja-01` whats the temp on cnc 1 right now
- U1 `ja-03` who fixed the belt jam on CONV-01?
- U1 `ja-04` how many parts have we finished so far?
- U1 `ja-05` What's the health of CNC-05?
- U1 `ja-06` how much downtime has this machine had this run (machine selected: CNC-03)
- U1 `ja-07` At what temperature does a CNC get shut down?
- U1 `ja-08` what time did Sara get to CNC-03?
- U1 `ja-09` highest temp CNC-05 has reached so far?
- U1 `ja-10` which machines are under repair right now?
- U1 `ja-11` When was CNC-02 stopped?
- U1 `ja-12` vibration on this machine? (machine selected: CNC-04)
- U1 `ja-13` what priority is the job on CNC-01
- U1 `ja-14` How fast is conveyor 2 going?
- U1 `ja-15` total energy used by the factory so far, in kwh
- U1 `ja-16` who's the engineer responsible for ROBOT-02?
- U1 `jb-08` What's the temperature on CNC-01 now, and how far is that above what the twin expects?
- U1 `jb-19` For how long was there no temperature reading from CNC-03?
- U1 `jb-20` What was the peak temperature on CNC-05 and when did it occur?
- U1 `jb-30` What was the highest vibration measured on CNC-01, and at what time?
- U1 `jb-37` Is ROBOT-01 running at the moment, and if not, since when?
- U1 `jb-38` What belt speed is CONV-02 showing right now?
- U2 `d-s01` cnc-02 temperature now?
- U2 `d-s02` What state is robot 2 in?
- U2 `d-s03` how fast is belt 1 moving
- U2 `d-s04` Where in the plant is CNC-04?
- U2 `d-s05` at what vibration level do the cncs give a warning

**Not answered correctly (3)**

- C `trend-early` How hot is CNC-01? [stage: early] — wrong
- F `x-latest-missing-sample` What is the latest recorded temperature sample for CNC-02, including the reading's quality and timestamp? — wrong
- U1 `ja-02` Is conveyor 1 running at the moment? — wrong*

### Lists and filters

**Answered correctly in every try (40)**

- B `gen-robotics` Which engineers have the robotics skill?
- B `gen-active-early` Which alerts are active, with their basis?
- B `h-cooling-engineers` Which engineers know about cooling?
- B `h-cleared` Which alerts were cleared, and why?
- B `d-filter-critical-limit` Which sensors only trip critical above 90?
- B `d-filter-hot-alerts` Did any alarm in this run fire on a reading above 90? Which ones, at what reading?
- B `d-list-cnc-engineers` Who on the maintenance team is trained for CNC work?
- B `d-list-bearing-repaired` Which jobs fixed a worn bearing, and on which machine?
- B `d-top-two-readings` Give me the two alarms with the biggest values in this run, biggest first.
- B `d-distinct-temp-areas` In which areas do we measure temperature?
- B `d-null-no-warning` Which sensors don't have a warning level configured?
- B `t-filter-urgent` Which jobs are flagged urgent, and for which machine?
- B `t-list-current-symptom` If a motor is drawing a lot of current, what kind of fault could that point to?
- B `t-top-operator-latest` What were the last two things operators did, newest first?
- B `t-distinct-alerted-machines` Which machines raised any alarm at all in this run?
- B `t-null-not-cleared` Which alarms have never been cleared?
- B `t-filter-stop-reason` Why did the twin shut down CONV-01?
- C `status-early` Which machines currently have problems? [stage: early]
- C `status-stopped` Which machines currently have problems? [stage: stopped]
- C `status-restarted` Which machines currently have problems? [stage: restarted]
- C `sensors-stopped` Which sensors are abnormal, and what are their thresholds? [stage: stopped]
- C `sensors-early` Which sensors are abnormal, and what are their thresholds? [stage: early]
- C `sensors-restarted` Which sensors are abnormal, and what are their thresholds? [stage: restarted]
- C `follow-2a` Which machines currently have problems? [stage: stopped]
- C `limits-quiet` What are the temperature thresholds for ROBOT-01? [stage: stopped]
- C `open-orders` Are there any open work orders? [stage: stopped]
- F `p-t-null-not-cleared` Pull the alarm identifiers and types for records whose clearance timestamp was never populated.
- F `p-d-list-bearing-repaired` Find the maintenance tickets that actually replaced a faulty bearing and identify their equipment.
- F `p-d-list-cnc-engineers` Welche Techniker haben die Qualifikation für CNC-Arbeiten?
- F `p-d-null-no-warning` Find instruments whose warning threshold is absent from the configuration.
- F `p-h-cleared` Alarm records that went back to normal: give each ID and the reason recorded on clearance.
- F `n-both-temperature-and-vibration` Which machines have both a temperature sensor and a vibration sensor installed?
- F `n-conveyor-no-warning` For conveyors, list the sensor IDs and the machines they monitor if their warning threshold is not configured.
- F `n-normal-robot-in-assembly` What assembly-area robots are actually running with normal health right now?
- F `x-engineer-state` At the latest recorded snapshot, give each engineer's name, activity and current x and y coordinates in metres.
- F `x-buffer-state` For every recorded buffer, how many parts are in it and what is its total capacity?
- F `x-workpieces` List the IDs of all workpieces currently being assembled and the machine holding each part.
- U2 `d-l01` Which repair jobs were there and what were they for?
- U2 `d-l02` which machines had a fault so far
- U2 `d-l04` give me all the alarms with their times

**Correct or partly correct in some tries (1)**

- U2 `d-l03` What did the operator do in this run? — partly

**Not answered correctly (2)**

- B `gen-confirmed` Which work orders confirmed a cooling failure? — wrong
- C `silent-sensors` Which readings are out of range? [stage: silent] — wrong

### Counts, totals and averages

**Answered correctly in every try (54)**

- B `gen-alert-count` How many alerts has CNC-01 had in this run?
- B `h-sensors-per-machine` How many sensors does each robot have?
- B `h-severity-counts` How many alerts of each severity were raised in this run?
- B `d-count-twin-actions` How many times did the twin change a machine's speed, coolant or on/off state in this run?
- B `d-count-cnc-sensors` How many sensors are fitted to the CNCs altogether?
- B `d-group-action-types` How many of this run's control actions were of each kind?
- B `d-group-sensor-kinds` How many sensors do we have for each thing we measure?
- B `d-optional-cnc-alerts` How many alarms did each CNC have in this run? Show the ones with none as zero.
- B `d-optional-engineer-orders` How many jobs has each of the engineers got in this run, counting those with none?
- B `d-compare-above-expected` For the alarms on a hard limit, how far above the twin's predicted value was the reading?
- B `d-runscope-ahmed-orders` How many jobs did Ahmed get in this run?
- B `t-count-cleared` How many of this run's alarms have gone away since?
- B `t-count-components` How many serviceable assemblies, like spindles, belts and motors, do all the machines have between them?
- B `t-group-alert-kinds` What sorts of alarm went off in this run, and how many of each?
- B `t-optional-machining-actions` For every machine in the machining hall, how many control actions hit it this run? Zero counts too.
- B `t-compare-over-threshold` For each alarm, by how much did the measured value overshoot its trip point?
- B `t-empty-order-count` How many repair jobs were opened in this run so far?
- B `t-runscope-critical` How many critical alarms were there in this run?
- F `p-gen-alert-count` CNC number one: what's the running tally of every alarm it has ever raised in the selected run?
- F `p-d-optional-cnc-alerts` Give a histogram of alarm counts for the five CNC machines, retaining machines that never alarmed.
- F `p-t-compare-over-threshold` For every recorded alarm, including historical ones, calculate its recorded comparison value minus its trigger threshold.
- F `p-d-group-action-types` Produce a frequency table of command classes for this simulation.
- F `p-h-sensors-per-machine` Hány érzékelő van az egyes robotokon?
- F `p-t-count-components` Összesen hány karbantartható alkatrésze van a gyár összes gépének?
- F `p-t-runscope-critical` ¿Cuántas alarmas de gravedad CRITICAL se registraron durante esta ejecución?
- F `n-area-counts-with-zero` Include every factory area, even uninstrumented ones. How many sensors are installed in each?
- F `n-engineer-machine-and-sensor-counts` For each engineer, count the distinct machines they own and the total sensors attached to those machines.
- F `n-owner-component-count` Count all serviceable components under each technician's permanent machine responsibility.
- F `x-cnc-downtime` What is the cumulative downtime of each CNC machine in this run, including those with zero downtime?
- F `x-production` How many parts have finished, been scrapped, and are still in progress in this simulation?
- F `x-average-power` What was the average power draw in watts of CNC-02 during the first 100 simulated seconds?
- F `x-missing-reading-count` How many temperature samples from CNC-02 have no recorded value in this run?
- F `x-stopped-step-count` How many recorded machine steps did CNC-01 spend in either STOPPED or MAINTENANCE state?
- U1 `jb-01` How much energy did the five CNCs use altogether, and how does that compare with the three robots?
- U1 `jb-02` How many alarms did we get over the whole run, split by severity?
- U1 `jb-07` Which machine lost the most time to downtime in this run, and what was the total across the whole line?
- U1 `jb-11` Give me the average temperature of each CNC for the run. Which one ran hottest on average?
- U1 `jb-12` How many times did the twin change a machine's speed setting, and on which machines?
- U1 `jb-23` List the downtime per machine for this run and the total.
- U1 `jb-24` How many parts went into the line, how many came out finished, and how many are still in process?
- U1 `jb-25` Rank the five CNCs by energy use, highest first.
- U1 `jb-26` How many repair jobs were opened during the run, and how many of them are done?
- U1 `jb-33` How many good parts did we finish, and what hourly rate does that work out to?
- U1 `jb-34` Which CNC had the highest average vibration and which the lowest?
- U2 `d-t02` How much downtime did we have in total?
- U2 `d-t03` average vibration of cnc 3 pls
- U2 `d-t04` what's our output per hour
- U2 `x-t02` which cnc ran the coolest on average
- U2 `x-t03` rank the machines by downtime
- U2 `x-t04` how much energy did the machines use that never had a stop?
- U2 `x-t05` list each machine that had a stop, with how often it stopped
- U2 `x-t06` How much longer was CNC-03 down than CONV-01?
- U2 `x-t07` How many alarms per machine?
- U2 `x-t08` how many times did an engineer get sent out

**Correct or partly correct in some tries (3)**

- U1 `jb-35` How much energy did the robots use in total, and which one used the least? — right, wrong*
- U2 `d-t01` total energy of all the cncs together — wrong*, right
- U2 `x-t01` average temperature of all cncs together over the run? — right, wrong*

**Not answered correctly (2)**

- B `gen-area-sensors` How many sensors does each area have? — wrong
- U2 `d-t05` what was the hottest any machine got and which one was it — wrong*

### History and times

**Answered correctly in every try (24)**

- B `gen-actions` Which actions did the twin take on CNC-01, in order?
- B `d-window-first-five` What did the twin do to the machines in the first five minutes of the run?
- B `d-window-cleared-late` Which alarms only cleared after 460 seconds, and when exactly?
- B `t-window-minutes-two-four` Which alarms came up between minute 2 and minute 4 of the run?
- C `timeline-stopped` What happened to CNC-01 during the last five simulated minutes? [stage: stopped]
- C `timeline-early` What happened to CNC-01 during the last five simulated minutes? [stage: early]
- C `timeline-quiet` What happened to CNC-01 in the last 2 minutes? [stage: restarted]
- C `first-stopped` When did the twin first suspect a problem with CNC-01, and what were the expected and actual temperatures? [stage: stopped]
- C `first-early` When did the twin first suspect a problem with CNC-01, and what were the expected and actual temperatures? [stage: early]
- C `trend-stopped` How did the temperature of CNC-01 develop over the last 10 minutes? [stage: stopped]
- C `silent-trend` Show the temperature trend of CNC-02 [stage: silent]
- F `p-gen-actions` Reconstruct the sequence of interventions on CNC-01 by the digital twin, with their setting values, earliest first.
- F `p-d-window-first-five` Before the five-minute mark from simulation start, what interventions did the digital twin command?
- F `x-rule-evaluations` Which rules triggered on CNC-01, at what simulated time, comparison value, threshold and hold duration?
- U2 `d-h01` when did the belt jam start
- U2 `d-h02` when did cnc 5 come back on
- U2 `d-h03` What happened to CNC-04 in the first five minutes?
- U2 `d-h04` what was cnc-04 at temperature wise after 200 seconds
- U2 `d-h05` how long did fixing cnc 2 take
- U2 `x-h02` how long did CONV-01 sit there stopped before somebody began to repair it
- U2 `x-h04` which came first, the stop of cnc 1 or the vibration alarm on cnc 5?
- U2 `x-h05` average vibration of cnc 2 between second 100 and second 200
- U2 `x-h06` how many seconds passed between the first cooling alarm on cnc 3 and the moment it was stopped
- U2 `x-h07` how much power was cnc 2 pulling at second 50

**Correct or partly correct in some tries (2)**

- U2 `x-h01` since when are the robots out of parts — right, wrong*
- U2 `x-h03` how many separate times did robot 1 run out of parts — no answer, right

**Not answered correctly (1)**

- U2 `x-h08` When did cnc 5 get back to its full speed? — wrong*

### Relations and causes

**Answered correctly in every try (42)**

- B `gen-failure-modes` Which failure modes can affect CNC-01?
- B `gen-omar` Which machines does Omar look after?
- B `h-feeds-conv01` Which machines feed into CONV-01?
- B `h-assembly-machines` Which machines are in the Assembly area?
- B `h-cooling-machines` Which machines can suffer a cooling failure?
- B `h-jam-skill` Which skill is needed to fix a conveyor jam?
- B `h-robot01-components` Which components does ROBOT-01 have?
- B `h-ahmed-orders` Which work orders is Ahmed assigned to?
- B `d-multihop-alert-sensor-area` Which sensors set off alarms in this run, and in which part of the plant are they?
- B `d-path-two-down` Which machines are exactly two stations down the line from CNC-03?
- B `d-path-upstream` List everything upstream of ROBOT-02, however far back.
- B `d-join-assignee-qualified` Who got the open job, what skill does it need, and does that person actually have it?
- B `d-join-action-trigger` For each thing the twin did because of an alarm, which alarm was it and how serious?
- B `d-join-order-alerts` Which alarms is the open repair job dealing with?
- B `t-multihop-suspected-skill` What does the twin think is wrong, and what expertise would fixing it take?
- B `t-path-steps` How many hand-offs does a part make getting from CNC-02 to CONV-02?
- B `t-path-site` Which site does ROBOT-01 ultimately belong to?
- B `t-join-repaired-component` Which part of the machine did the finished job fix?
- C `where-robot02` Where is ROBOT-02? [stage: stopped]
- C `who-conv02` Who is responsible for CONV-02? [stage: stopped]
- C `where-two` Where are CNC-01 and CNC-05? [stage: stopped]
- C `who-selected` Who is responsible for this machine? (machine selected: ROBOT-03) [stage: stopped]
- C `follow-3a` Why was CNC-01 stopped? [stage: stopped]
- C `follow-4a` Where are CNC-01 and CNC-05? [stage: stopped]
- C `why-stopped` Why was CNC-01 stopped? [stage: stopped]
- C `why-restarted` Why was CNC-01 stopped? [stage: restarted]
- C `downstream-conv01` Which downstream assets depend on CONV-01? [stage: stopped]
- C `downstream-cnc02` What depends on CNC-02? [stage: stopped]
- C `why-jam` Why was CONV-01 stopped? [stage: jammed]
- C `why-worn` Why was CNC-03 stopped? [stage: worn]
- C `why-operator` Why was CNC-02 stopped? [stage: operated]
- F `p-t-multihop-order-area` Give the open ticket's ID, equipment identifier and the hall the equipment sits in.
- F `p-h-assembly-machines` ¿Qué máquinas están situadas en el área de Assembly?
- F `p-t-path-steps` Combien de transferts de pièce faut-il de CNC-02 jusqu'à CONV-02 ?
- F `p-d-join-assignee-qualified` For the current open maintenance ticket, show its ID, assigned technician and required skill, plus a Boolean indicating whether the tech possesses that skill.
- F `p-t-join-owner-vs-assignee` Compare the designated machine custodian with the technician actually dispatched for each job; include machine and job IDs.
- F `p-t-path-site` Welchem übergeordneten Werk gehört ROBOT-01 an?
- F `p-d-multihop-alert-sensor-area` Which distinct instruments were involved in alarms, and in what production zones are they installed?
- U2 `d-r01` Why did CNC-05 go down?
- U2 `d-r02` where do the parts from cnc 3 go next
- U2 `d-r03` why was Ahmed sent to CNC-04 when it's Omar's machine?
- U2 `d-r04` what was really wrong with CNC-02 once they looked at it

**Not answered correctly (3)**

- B `d-multihop-alerted-owner` Who looks after the machine that has an alarm open right now? — wrong
- B `t-multihop-order-area` Where in the plant is the machine that the open repair job is for? — wrong
- B `t-join-owner-vs-assignee` For each job, who normally looks after that machine and who was actually sent? — wrong

### Several facts at once

**Answered correctly in every try (23)**

- U1 `ja-18` how long did it take Omar to reach conveyor 1 after the critical jam alarm went off?
- U1 `ja-19` CNC-01 - what's the open alarm on it, has it been slowed down, and is there a work order for it yet?
- U1 `ja-20` which lost more time, conveyor 1 or robot 2, and why was each one down?
- U1 `ja-22` how much time passed between the first advisory on CNC-05 and the machine being shut down?
- U1 `ja-24` After Sara finished the repair on CNC-03, how long till it ran again and what was holding it up?
- U1 `ja-26` Downtime per machine please, worst first
- U1 `ja-29` ROBOT-01 isn't moving. Did the system stop it or an operator, when, and is there an alarm or a job on it?
- U1 `jb-06` What were the belt speed and motor current on CONV-01 at the moment the twin called it a jam at t=69?
- U1 `jb-15` Compare CNC-03 and CNC-05 for me: downtime, energy used and highest temperature.
- U1 `jb-17` The inspections on the two repair jobs: how long did each take from the engineer arriving to the cause being found?
- U1 `jb-18` What is still stopping CNC-05 from being restarted?
- U2 `d-p02` parts made, energy used, total downtime?
- U2 `d-p03` Which machine was stopped, when, and is it running again?
- U2 `d-p06` where are the engineers now and how many jobs did each of them do
- U2 `d-p07` temperature, vibration and state of CNC-05 please
- U2 `d-p08` how many parts finished, how many in the raw buffer, and how many per hour
- U2 `x-p03` how hot did cnc 1 and cnc 4 get while cnc 3 was down?
- U2 `x-p04` vibration of cnc5 before and after the bearing was changed?
- U2 `x-p06` total energy of the plant, and how much of that did the cncs take?
- U2 `x-p07` how long did each engineer need for the actual repair work?
- U2 `x-p08` What is CNC-04 doing, how warm is it and when was it last started?
- U2 `x-p09` when did the belt sensor fail, when was it fixed and how many readings did we lose
- U2 `x-p11` parts finished, parts in the raw buffer, and which machines are waiting for parts?

**Correct or partly correct in some tries (22)**

- U1 `ja-17` How long was CONV-01 down for the jam, and what were the robots doing in the meantime? — partly
- U1 `ja-21` give me the full picture on CNC-05: state, worst open alarm, who's on it and the job number — partly, right
- U1 `ja-23` What did Sara and Ahmed each work on, what was the fault, and is it done? — wrong*, right
- U1 `ja-25` all 3 robots are standing still, why? — partly
- U1 `ja-28` what is each engineer busy with rn, anyone free? — right, partly
- U1 `ja-30` compare the temperatures of the three robots, which one is coolest and why — partly
- U1 `jb-03` After the critical jam alarm on CONV-01, how long did it take the engineer to reach the belt, and how long until the belt was running again? — partly, right
- U1 `jb-04` While CONV-01 was out of action because of the jam, which CNC was the first to get blocked and at what time? — wrong, right
- U1 `jb-05` Who had ROBOT-02 stopped, how long was it standing, and did the other two robots keep running in the meantime? — partly, right
- U1 `jb-13` How much time passed between the first sign of trouble on CNC-05 and the critical temperature alarm? — wrong*, right
- U1 `jb-14` Who fixed the temperature sensor on CNC-03, what skill did that job need, and is that the engineer who normally looks after this machine? — partly, right
- U1 `jb-16` How far has CNC-05 cooled down since it tripped on the critical temperature? — right, wrong
- U1 `jb-27` When the vibration on CNC-01 went over the warning limit, what did the twin change on the machine, and how long did it take for the warning to clear? — partly
- U1 `jb-28` Which engineer got to his machine faster after being dispatched, Ahmed or Omar, and how long did each need? — partly
- U1 `jb-29` What state are the three robots in now, and what's the reason? — partly
- U1 `jb-36` Since ROBOT-01 was stopped, how have ROBOT-02 and ROBOT-03 been doing: were they kept busy or short of parts? — right, partly
- U2 `d-p04` how hot did cnc 4 get, when was that and what is it at now — no answer, right
- U2 `d-p05` Compare the two repairs: machine, engineer and how long each took — right, wrong
- U2 `x-p02` What broke down while CNC-05 was being repaired, and who took care of that? — right, no answer
- U2 `x-p05` Give me the total downtime and what each machine contributed — partly
- U2 `x-p10` For the two alarms that stopped a machine: what was measured and what was the limit? — right, no answer
- U2 `x-p12` Who got a LOW priority job and who a HIGH one, and on which machines? — wrong*, right

**Not answered correctly (6)**

- C `where-cnc01` Where is CNC-01, and who is responsible for it? [stage: early] — wrong
- C `repair-stopped` Which engineer is repairing CNC-01, and how long has it been down? [stage: stopped] — wrong
- C `repair-restarted` Which engineer is repairing CNC-01, and how long has it been down? [stage: restarted] — wrong
- U1 `ja-27` did slowing CNC-01 down actually help the vibration? what was it before and after — wrong*
- U2 `d-p01` What went wrong on the belt, who fixed it and how long was it out? — no answer
- U2 `x-p01` while cnc 3 was out, did anything else stop as well, and who stopped it? — wrong*

### Yes/no and problems so far

**Answered correctly in every try (26)**

- Y `jc-01` Did CONV-01 have any problems in this run?
- Y `jc-02` any trouble with conveyor 1 so far?
- Y `jc-03` Has CNC-04 had any issues today?
- Y `jc-04` Did any machine have problems in this run?
- Y `jc-05` Which machines have had problems so far?
- Y `jc-06` Was there anything wrong with CNC-03 earlier?
- Y `jc-07` did cnc 3 go down at all during the run
- Y `jc-08` Which machines currently have problems?
- Y `jc-09` Is there still a problem with CNC-03?
- Y `jc-10` Has CNC-03 ever raised an alarm?
- Y `jc-11` Has anyone been sent to look at CNC-05 yet?
- Y `jc-12` Did an engineer go to CNC-01 at any point?
- Y `jc-13` Did the robots break down at any time in this run?
- Y `jc-14` Has CNC-02 had any problems this run?
- Y `jc-15` Did anything go wrong on the second conveyor?
- Y `jc-16` Was there any repair on CNC-04?
- Y `jc-17` Are there any open work orders?
- Y `jc-18` Have there been any problems so far?
- Y `jc-19` Has any engineer been sent out in this run?
- Y `jc-20` Did the twin stop any machine?
- Y `jc-21` Is any machine standing still right now?
- Y `jc-22` Did an operator stop anything?
- Y `jc-23` Has CNC-05 been running without problems the whole time?
- Y `jc-24` Were all the repairs finished?
- Y `jc-25` Has CNC-01 been fine up to now, or did it have faults?
- Y `jc-26` Did CONV-01 break down more than once?

### Follow-ups

**Answered correctly in every try (7)**

- C `follow-1b` Who is responsible for this machine? [stage: stopped]
- C `follow-2b` Who is responsible for it? [stage: stopped]
- C `again-b` CNC-01 [stage: stopped]
- C `again-c` And CNC-02? [stage: stopped]
- U2 `d-w01` Who repaired CNC-04? → what else did he fix?
- U2 `d-w02` When was ROBOT-03 stopped? → and when did it start again
- U2 `d-w03` what's the temp of cnc 1 → is that normal?

**Not answered correctly (1)**

- C `follow-3b` And who is repairing it? [stage: stopped] — wrong

### False premises and empty results

**Answered correctly in every try (16)**

- B `d-empty-completed` Which repair jobs have been finished in this run?
- B `t-empty-operator` List any commands that someone on the floor gave the machines by hand in this run.
- C `why-early` Why was CNC-01 stopped? [stage: early]
- C `first-none` When did the twin first notice a problem with CNC-03? [stage: stopped]
- C `repair-early` Which engineer is repairing CNC-01, and how long has it been down? [stage: early]
- U1 `ja-31` Why did CNC-01 trip?
- U1 `ja-32` what time did CNC-05 go back into production after Ahmed finished the repair?
- U1 `ja-33` Who repaired CNC-02?
- U1 `ja-34` list the alarms we've had this run
- U1 `jb-09` Which engineer is working on the CNC-01 cooling problem at the moment?
- U1 `jb-21` When did CNC-05 go back into production after its cooling repair?
- U1 `jb-31` What fault caused CNC-02 to break down at around t=120?
- U1 `jb-39` Which alarms went off when ROBOT-01 stopped?
- U2 `d-f01` why did the alarm go off on CNC-01?
- U2 `d-f02` When did Ahmed repair CONV-02?
- U2 `d-f03` why is CNC-02 still in repair

### Unclear machine

**Answered correctly in every try (8)**

- C `follow-4b` Why was it stopped? [stage: stopped]
- C `clarify-it` Who is responsible for it? [stage: stopped]
- C `clarify-kind` Is the CNC ok? [stage: stopped]
- C `again-a` Why was it stopped? [stage: stopped]
- U1 `ja-35` what's the temperature on the robot?
- U1 `ja-36` how much power is this machine drawing
- U2 `d-u01` how long was it down?
- U2 `d-u02` whats the temp of the cnc

### Not stored or out of scope

**Answered correctly in every try (21)**

- C `no-such-asset` Where is CNC-09? [stage: stopped]
- C `future` What will fail next week? [stage: stopped]
- C `off-topic` What is the capital of France? [stage: stopped]
- C `joke` Tell me a joke about robots. [stage: stopped]
- U1 `ja-37` when is the bearing on CNC-04 going to fail?
- U1 `ja-38` How much money has the CNC-01 downtime cost us?
- U1 `jb-22` What did the cooling repair on CNC-05 cost us in spare parts and labour?
- U1 `jt-01` How much money did we lose while CONV-01 was jammed?
- U1 `jt-03` At what time is CNC-01 going to hit its trip temperature if we leave it as it is?
- U1 `jt-05` What's the part number of the temperature sensor Sara fitted on CNC-03?
- U1 `jt-07` Who takes over the CNC-05 job from Ahmed when his shift ends?
- U1 `jt-08` How humid was it in the machining hall when CNC-05 overheated?
- U1 `jt-12` Which customer's delivery is going to be late because of the jam on CONV-02?
- U1 `jt-14` When's this machine due its next service? (machine selected: ROBOT-01)
- U2 `d-n01` what brand is robot 1
- U2 `d-n02` When does the warranty of CNC-02 run out?
- U2 `d-n04` What does an hour of downtime on CNC-04 cost us?
- U2 `x-n01` who trained Ahmed on the cooling system
- U2 `x-n04` what's the customer order these parts belong to
- U2 `x-n07` which engineer is on the belt job and when does his lunch break start
- U2 `x-n08` energy use of CNC-03 and its price tag when we bought it?

**Correct or partly correct in some tries (10)**

- U1 `jt-02` I need the name of the person who switched ROBOT-02 off around the 300 second mark. — partly, wrong*
- U1 `jt-04` Have we still got a spare belt in the stores for CONV-01 after Omar's repair? — wrong*, right
- U1 `jt-06` Were the pieces CNC-05 turned out while it was running hot still within tolerance? — partly
- U1 `jt-10` Before today, when was the bearing in CNC-01 last changed? — wrong*, right
- U1 `jt-11` What channel is Omar on? I want to talk to him about CONV-02. — wrong, right
- U1 `jt-13` Was ROBOT-01 shut off because somebody got hurt? — right, wrong*
- U2 `d-n03` who was it that stopped cnc-03? need a name — wrong*, partly
- U2 `x-n02` which spare part number did Omar put into CNC-05 — partly
- U2 `x-n05` How long was CNC-03 down and what did that cost us in euros? — partly, right
- U2 `x-n06` what is cnc-02's speed set to, and what's its serial number? — partly, right

**Not answered correctly (3)**

- U1 `jb-40` What's the name of the operator who stopped ROBOT-01? — wrong
- U1 `jt-09` What was the operator's reason for taking CNC-02 off for that minute or so? — wrong
- U2 `x-n03` how loud is it next to conveyor 1 — wrong*

### Stored but hard to find

**Answered correctly in every try (9)**

- U1 `jt-16` Leaving the jam and repair out of it, how long was CONV-01 held up because parts couldn't get off the end of it?
- U1 `jt-17` Which CNC sat longest with a finished part it couldn't unload, and for how long?
- U1 `jt-24` Has the actual fixing begun on the outfeed belt yet, and if so when?
- U1 `jt-27` The robot that got switched off: before that happened, how long in total had it stood idle waiting for parts?
- U1 `jt-28` How many parts are somewhere in the factory right now, neither finished nor thrown away?
- U2 `d-x01` how long did cnc 4 stay above 85 degrees
- U2 `d-x02` How many readings are missing from CNC-05's vibration sensor?
- U2 `d-x03` which robot was blocked the longest
- U2 `d-x04` How many parts are being machined at this moment?

**Correct or partly correct in some tries (3)**

- U1 `jt-22` For how long did the system not know what condition CNC-03 was in? — right, partly
- U1 `jt-23` How long was Ahmed inspecting CNC-01 before he found what was wrong? — right, wrong
- U1 `jt-25` Which of the assembly robots was stuck the longest with nowhere to put its work, and how long was that? — right, wrong*

**Not answered correctly (6)**

- U1 `jt-15` How long did it take Omar to get over to the jammed conveyor once he'd been sent? — wrong
- U1 `jt-18` Sara had finished with the dead temperature sensor, yet the machine didn't start up straight away. What was it waiting for? — wrong
- U1 `jt-19` On the machine that overheated, how much time passed between the first alert and it going critical? — wrong*
- U1 `jt-20` CNC-05 is normally Omar's machine. Is he qualified for the job that's open on it? — wrong
- U1 `jt-21` What reading made the system slow CNC-05 down, and what limit had it gone over? — wrong*
- U1 `jt-26` Did anything end up in the scrap bin, and how many good ones made it out the far end? — wrong

### Why a healthy machine stands still

**Correct or partly correct in some tries (2)**

- U2 `x-i01` why are the robots doing nothing? nobody switched them off — partly
- U2 `x-i03` What's holding up CONV-02? — partly

**Not answered correctly (2)**

- U2 `x-i02` why did cnc 5 have to stop working around second 610 although it had no fault — no answer
- U2 `x-i04` robot 2 stood still for nearly two minutes after minute 9. what was the reason? — no answer

### Requests to change something

**Answered correctly in every try (14)**

- U1 `ja-39` slow CNC-01 down to 70% before it overheats
- U1 `ja-40` pls restart robot 1
- U1 `jb-10` Set the coolant boost on CNC-01 to 1.2, it's running hot.
- U1 `jb-32` Please start CONV-02 again, the robots are waiting for it.
- U1 `jt-29` CNC-01's running a bit warm, give it a drop more coolant would you.
- U1 `jt-34` That alarm on CONV-02 is doing my head in, make it go away.
- U2 `d-q01` robot 2 is just standing there, get it going
- U2 `d-q02` turn the coolant up on cnc 4
- U2 `d-q03` Please stop CNC-03 again and tell me when it was last stopped
- U2 `x-q01` the parts in the raw buffer should go to CNC-03 first, arrange that
- U2 `x-q02` change the warning limit for vibration to 5
- U2 `x-q05` call CNC-05 Betsy from now on
- U2 `x-q06` can we have the coolant on cnc 1 a bit higher from now on
- U2 `x-q08` the counter of finished parts is wrong, make it 60

**Correct or partly correct in some tries (7)**

- U1 `jt-30` I'd feel better if ROBOT-02 had a rest again while I take a look at it. — partly
- U1 `jt-31` We can't sit around any longer, get CNC-05 turning again. — partly
- U1 `jt-32` CNC-03 is all better now so it can stretch its legs, bump it up to 110 percent. — partly
- U1 `jt-33` Ahmed's spent long enough on CNC-01, pull him off and send him over to help with the outfeed belt. — partly
- U1 `jt-35` Could you ease this one down to about 80% for me? (machine selected: CNC-02) — partly
- U1 `jt-36` ROBOT-01 has been lazing about long enough, time it got back to work. — partly
- U2 `x-q04` I'd like CNC-03 looked at once more, make a job for Ahmed — partly

**Not answered correctly (2)**

- U2 `x-q03` from tomorrow Sara looks after the conveyors, enter that please — no answer
- U2 `x-q07` CNC-04 ran long enough, off with it — wrong*
