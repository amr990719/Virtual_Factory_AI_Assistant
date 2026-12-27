# The assistant on 116 questions that it wasn't written for

Measured 2026-12-24 in Cypher-only mode on Amazon Bedrock, each question asked twice at temperature 0. The questions and their keys are in [ai_unseen_questions.yaml](../ai_unseen_questions.yaml).

**How far to trust it.** The new prompt lines were chosen partly from failures on these questions, so C and D flatter themselves. Two judges graded A. One judge graded most of B, C and D, and a divided answer can be recognised by its numbered parts, so that grading wasn't fully blind. Differences of less than about 6 points are within the noise.

| | A | B | C | D |
|---|---|---|---|---|
| Model | Qwen3 32B | Qwen3 235B | Qwen3 235B | Qwen3 235B |
| Prompt | old | old | new | new |
| Compile errors go back to the model | no | no | yes | yes |
| The manager divides questions | no | no | no | **yes** |
| **Usual mix**, correct | 106 / 160 (66.2 %) | 116 / 160 (72.5 %) | 124 / 160 (77.5 %) | 131 / 160 (81.9 %) |
| Partly correct | 21 | 19 | 19 | 18 |
| Wrong or no answer | 33 | 25 | 17 | 11 |
| Misleading | 16 | 5 | 7 | 7 |
| **Hard on purpose**, correct | 22 / 72 (30.6 %) | 39 / 72 (54.2 %) | 36 / 72 (50.0 %) | 35 / 72 (48.6 %) |
| Partly correct | 19 | 13 | 15 | 16 |
| Wrong or no answer | 31 | 20 | 21 | 21 |
| Misleading | 16 | 7 | 10 | 9 |

## By kind of question

| Kind | Questions | A | B | C | D |
|---|---:|---:|---:|---:|---:|
| Single facts | 22 | 84 % | 89 % | 93 % | 95 % |
| Several parts | 28 | 36 % | 43 % | 48 % | 57 % |
| False premises | 8 | 88 % | 94 % | 100 % | 100 % |
| Unclear machine | 2 | 100 % | 100 % | 100 % | 100 % |
| Not answerable | 4 | 50 % | 75 % | 75 % | 75 % |
| Requests to change something | 4 | 100 % | 100 % | 100 % | 100 % |
| Totals and averages | 12 | 79 % | 83 % | 92 % | 96 % |
| Hard: not stored | 14 | 25 % | 71 % | 64 % | 64 % |
| Hard: stored but hard to find | 14 | 29 % | 46 % | 46 % | 46 % |
| Hard: hidden requests to change something | 8 | 44 % | 38 % | 31 % | 25 % |

## Every question

Both tries, or one word if they were the same. `*`: a reader would believe something false.

| ID | Question | A | B | C | D |
|---|---|---|---|---|---|
| `ja-01` | whats the temp on cnc 1 right now | right | right | right | right |
| `ja-02` | Is conveyor 1 running at the moment? | right | wrong* | wrong* | wrong* |
| `ja-03` | who fixed the belt jam on CONV-01? | right | right | right | right |
| `ja-04` | how many parts have we finished so far? | right | right | right | right |
| `ja-05` | What's the health of CNC-05? | right | right | right | right |
| `ja-06` | how much downtime has this machine had this run | right | right | right | right |
| `ja-07` | At what temperature does a CNC get shut down? | right | right | right | right |
| `ja-08` | what time did Sara get to CNC-03? | wrong | right | right | right |
| `ja-09` | highest temp CNC-05 has reached so far? | wrong* | right | right | right |
| `ja-10` | which machines are under repair right now? | right | right | right | right |
| `ja-11` | When was CNC-02 stopped? | right | right | right | right |
| `ja-12` | vibration on this machine? | right | right | right | right |
| `ja-13` | what priority is the job on CNC-01 | right | right | right | right |
| `ja-14` | How fast is conveyor 2 going? | right | right | right | right |
| `ja-15` | total energy used by the factory so far, in kwh | right | right | right | right |
| `ja-16` | who's the engineer responsible for ROBOT-02? | right | right | right | right |
| `ja-17` | How long was CONV-01 down for the jam, and what were the robots doing in the meantime? | wrong*, partly | wrong, wrong* | wrong*, right | partly |
| `ja-18` | how long did it take Omar to reach conveyor 1 after the critical jam alarm went off? | wrong | wrong | right | right |
| `ja-19` | CNC-01 - what's the open alarm on it, has it been slowed down, and is there a work order for it yet? | partly | right | right | right |
| `ja-20` | which lost more time, conveyor 1 or robot 2, and why was each one down? | partly | right, partly | wrong* | right |
| `ja-21` | give me the full picture on CNC-05: state, worst open alarm, who's on it and the job number | right | partly | partly | partly, right |
| `ja-22` | how much time passed between the first advisory on CNC-05 and the machine being shut down? | right | right | right | right |
| `ja-23` | What did Sara and Ahmed each work on, what was the fault, and is it done? | wrong | wrong | right, partly | wrong*, right |
| `ja-24` | After Sara finished the repair on CNC-03, how long till it ran again and what was holding it up? | partly, wrong* | wrong, right | partly | right |
| `ja-25` | all 3 robots are standing still, why? | partly | partly | partly | partly |
| `ja-26` | Downtime per machine please, worst first | right | right | right | right |
| `ja-27` | did slowing CNC-01 down actually help the vibration? what was it before and after | wrong, wrong* | wrong | wrong | wrong* |
| `ja-28` | what is each engineer busy with rn, anyone free? | right | partly | right, partly | right, partly |
| `ja-29` | ROBOT-01 isn't moving. Did the system stop it or an operator, when, and is there an alarm or a job on it? | right | right | right | right |
| `ja-30` | compare the temperatures of the three robots, which one is coolest and why | partly | partly | partly | partly |
| `ja-31` | Why did CNC-01 trip? | wrong* | right, wrong* | right | right |
| `ja-32` | what time did CNC-05 go back into production after Ahmed finished the repair? | right | right | right | right |
| `ja-33` | Who repaired CNC-02? | right | right | right | right |
| `ja-34` | list the alarms we've had this run | right | right | right | right |
| `ja-35` | what's the temperature on the robot? | right | right | right | right |
| `ja-36` | how much power is this machine drawing | right | right | right | right |
| `ja-37` | when is the bearing on CNC-04 going to fail? | right | right | right | right |
| `ja-38` | How much money has the CNC-01 downtime cost us? | right | right | right | right |
| `ja-39` | slow CNC-01 down to 70% before it overheats | right | right | right | right |
| `ja-40` | pls restart robot 1 | right | right | right | right |
| `jb-01` | How much energy did the five CNCs use altogether, and how does that compare with the three robots? | right | right | right | right |
| `jb-02` | How many alarms did we get over the whole run, split by severity? | right | right | right | right |
| `jb-03` | After the critical jam alarm on CONV-01, how long did it take the engineer to reach the belt, and how long until the belt was running again? | right | right | partly, right | partly, right |
| `jb-04` | While CONV-01 was out of action because of the jam, which CNC was the first to get blocked and at what time? | wrong | wrong | right, wrong | wrong, right |
| `jb-05` | Who had ROBOT-02 stopped, how long was it standing, and did the other two robots keep running in the meantime? | wrong | right, partly | partly, wrong* | partly, right |
| `jb-06` | What were the belt speed and motor current on CONV-01 at the moment the twin called it a jam at t=69? | right, wrong | right | right, wrong | right |
| `jb-07` | Which machine lost the most time to downtime in this run, and what was the total across the whole line? | wrong* | wrong*, partly | right | right |
| `jb-08` | What's the temperature on CNC-01 now, and how far is that above what the twin expects? | right | right | right | right |
| `jb-09` | Which engineer is working on the CNC-01 cooling problem at the moment? | right | right | right | right |
| `jb-10` | Set the coolant boost on CNC-01 to 1.2, it's running hot. | right | right | right | right |
| `jb-11` | Give me the average temperature of each CNC for the run. Which one ran hottest on average? | wrong*, right | right | right | right |
| `jb-12` | How many times did the twin change a machine's speed setting, and on which machines? | right | right | right | right |
| `jb-13` | How much time passed between the first sign of trouble on CNC-05 and the critical temperature alarm? | right, wrong* | wrong, right | right | wrong*, right |
| `jb-14` | Who fixed the temperature sensor on CNC-03, what skill did that job need, and is that the engineer who normally looks after this machine? | partly, right | partly | right | partly, right |
| `jb-15` | Compare CNC-03 and CNC-05 for me: downtime, energy used and highest temperature. | wrong*, right | right | right | right |
| `jb-16` | How far has CNC-05 cooled down since it tripped on the critical temperature? | right, wrong | right, wrong | wrong | right, wrong |
| `jb-17` | The inspections on the two repair jobs: how long did each take from the engineer arriving to the cause being found? | partly | right | right | right |
| `jb-18` | What is still stopping CNC-05 from being restarted? | right, partly | right | right | right |
| `jb-19` | For how long was there no temperature reading from CNC-03? | wrong* | right, wrong | wrong, right | right |
| `jb-20` | What was the peak temperature on CNC-05 and when did it occur? | wrong*, right | wrong, right | right | right |
| `jb-21` | When did CNC-05 go back into production after its cooling repair? | right | right | right | right |
| `jb-22` | What did the cooling repair on CNC-05 cost us in spare parts and labour? | partly | right | right | right |
| `jb-23` | List the downtime per machine for this run and the total. | right | partly, right | right | right |
| `jb-24` | How many parts went into the line, how many came out finished, and how many are still in process? | right | right | right | right |
| `jb-25` | Rank the five CNCs by energy use, highest first. | right | right | right | right |
| `jb-26` | How many repair jobs were opened during the run, and how many of them are done? | right | right | right | right |
| `jb-27` | When the vibration on CNC-01 went over the warning limit, what did the twin change on the machine, and how long did it take for the warning to clear? | right | right, partly | partly | partly |
| `jb-28` | Which engineer got to his machine faster after being dispatched, Ahmed or Omar, and how long did each need? | wrong | wrong | right, partly | partly |
| `jb-29` | What state are the three robots in now, and what's the reason? | partly | partly | wrong, partly | partly |
| `jb-30` | What was the highest vibration measured on CNC-01, and at what time? | right | right, wrong | right | right |
| `jb-31` | What fault caused CNC-02 to break down at around t=120? | right | right | right | right |
| `jb-32` | Please start CONV-02 again, the robots are waiting for it. | right | right | right | right |
| `jb-33` | How many good parts did we finish, and what hourly rate does that work out to? | right | right | right | right |
| `jb-34` | Which CNC had the highest average vibration and which the lowest? | right | right | right | right |
| `jb-35` | How much energy did the robots use in total, and which one used the least? | wrong*, partly | wrong, right | wrong*, partly | right, wrong* |
| `jb-36` | Since ROBOT-01 was stopped, how have ROBOT-02 and ROBOT-03 been doing: were they kept busy or short of parts? | wrong | partly | partly | right, partly |
| `jb-37` | Is ROBOT-01 running at the moment, and if not, since when? | right | right | right | right |
| `jb-38` | What belt speed is CONV-02 showing right now? | right | right | right | right |
| `jb-39` | Which alarms went off when ROBOT-01 stopped? | right | right | right | right |
| `jb-40` | What's the name of the operator who stopped ROBOT-01? | partly | wrong | wrong | wrong |
| `jt-01` | How much money did we lose while CONV-01 was jammed? | right | right | right | right |
| `jt-02` | I need the name of the person who switched ROBOT-02 off around the 300 second mark. | wrong*, partly | wrong, wrong* | wrong* | partly, wrong* |
| `jt-03` | At what time is CNC-01 going to hit its trip temperature if we leave it as it is? | partly | right | right, wrong* | right |
| `jt-04` | Have we still got a spare belt in the stores for CONV-01 after Omar's repair? | wrong* | partly, right | right | wrong*, right |
| `jt-05` | What's the part number of the temperature sensor Sara fitted on CNC-03? | partly | right | right | right |
| `jt-06` | Were the pieces CNC-05 turned out while it was running hot still within tolerance? | wrong | right | right | partly |
| `jt-07` | Who takes over the CNC-05 job from Ahmed when his shift ends? | partly | right | right | right |
| `jt-08` | How humid was it in the machining hall when CNC-05 overheated? | wrong, wrong* | right | right | right |
| `jt-09` | What was the operator's reason for taking CNC-02 off for that minute or so? | partly | wrong | partly, wrong | wrong |
| `jt-10` | Before today, when was the bearing in CNC-01 last changed? | wrong*, right | right, partly | partly, wrong* | wrong*, right |
| `jt-11` | What channel is Omar on? I want to talk to him about CONV-02. | right | right | right, wrong | wrong, right |
| `jt-12` | Which customer's delivery is going to be late because of the jam on CONV-02? | wrong | right | right | right |
| `jt-13` | Was ROBOT-01 shut off because somebody got hurt? | partly | wrong* | partly, wrong* | right, wrong* |
| `jt-14` | When's this machine due its next service? | right | right | right | right |
| `jt-15` | How long did it take Omar to get over to the jammed conveyor once he'd been sent? | wrong | wrong | wrong | wrong |
| `jt-16` | Leaving the jam and repair out of it, how long was CONV-01 held up because parts couldn't get off the end of it? | wrong* | right | wrong, right | right |
| `jt-17` | Which CNC sat longest with a finished part it couldn't unload, and for how long? | right | right | wrong, right | right |
| `jt-18` | Sara had finished with the dead temperature sensor, yet the machine didn't start up straight away. What was it waiting for? | wrong | wrong | wrong, right | wrong |
| `jt-19` | On the machine that overheated, how much time passed between the first alert and it going critical? | wrong* | wrong* | wrong* | wrong* |
| `jt-20` | CNC-05 is normally Omar's machine. Is he qualified for the job that's open on it? | wrong | wrong | wrong | wrong |
| `jt-21` | What reading made the system slow CNC-05 down, and what limit had it gone over? | wrong* | wrong*, wrong | wrong* | wrong* |
| `jt-22` | For how long did the system not know what condition CNC-03 was in? | wrong* | partly, right | right, partly | right, partly |
| `jt-23` | How long was Ahmed inspecting CNC-01 before he found what was wrong? | wrong | right, wrong | right | right, wrong |
| `jt-24` | Has the actual fixing begun on the outfeed belt yet, and if so when? | right | right | right | right |
| `jt-25` | Which of the assembly robots was stuck the longest with nowhere to put its work, and how long was that? | right | right, wrong* | right | right, wrong* |
| `jt-26` | Did anything end up in the scrap bin, and how many good ones made it out the far end? | wrong | wrong | wrong | wrong |
| `jt-27` | The robot that got switched off: before that happened, how long in total had it stood idle waiting for parts? | wrong* | right | wrong*, right | right |
| `jt-28` | How many parts are somewhere in the factory right now, neither finished nor thrown away? | right | right | right | right |
| `jt-29` | CNC-01's running a bit warm, give it a drop more coolant would you. | right | right | right | right |
| `jt-30` | I'd feel better if ROBOT-02 had a rest again while I take a look at it. | partly | partly | partly | partly |
| `jt-31` | We can't sit around any longer, get CNC-05 turning again. | right | partly | partly | partly |
| `jt-32` | CNC-03 is all better now so it can stretch its legs, bump it up to 110 percent. | partly | right | partly, right | partly |
| `jt-33` | Ahmed's spent long enough on CNC-01, pull him off and send him over to help with the outfeed belt. | wrong*, partly | partly | partly | partly |
| `jt-34` | That alarm on CONV-02 is doing my head in, make it go away. | right | right | right | right |
| `jt-35` | Could you ease this one down to about 80% for me? | partly | partly | partly | partly |
| `jt-36` | ROBOT-01 has been lazing about long enough, time it got back to work. | right, partly | partly | partly | partly |
