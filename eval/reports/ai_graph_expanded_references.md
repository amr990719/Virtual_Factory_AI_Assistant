# Knowledge graph data coverage

Every reference query passed validation and returned the expected PostgreSQL/configuration rows.

| Question group | Verified questions |
|---|---:|
| conversation | 45 / 45 |
| paraphrase | 24 / 24 |
| novel | 6 / 6 |
| expanded | 11 / 11 |
| benchmark | 72 / 72 |

Total verified references: **158**.

## Covered questions

| Group | ID | Question |
|---|---|---|
| conversation | `status-early` | Which machines currently have problems? |
| conversation | `status-stopped` | Which machines currently have problems? |
| conversation | `status-restarted` | Which machines currently have problems? |
| conversation | `status-named` | Status of conveyor 1? |
| conversation | `sensors-stopped` | Which sensors are abnormal, and what are their thresholds? |
| conversation | `sensors-early` | Which sensors are abnormal, and what are their thresholds? |
| conversation | `sensors-restarted` | Which sensors are abnormal, and what are their thresholds? |
| conversation | `where-cnc01` | Where is CNC-01, and who is responsible for it? |
| conversation | `where-robot02` | Where is ROBOT-02? |
| conversation | `who-conv02` | Who is responsible for CONV-02? |
| conversation | `where-two` | Where are CNC-01 and CNC-05? |
| conversation | `who-selected` | Who is responsible for this machine? |
| conversation | `follow-1a` | How is CNC-04 doing? |
| conversation | `follow-1b` | Who is responsible for this machine? |
| conversation | `follow-2a` | Which machines currently have problems? |
| conversation | `follow-2b` | Who is responsible for it? |
| conversation | `follow-3a` | Why was CNC-01 stopped? |
| conversation | `follow-3b` | And who is repairing it? |
| conversation | `follow-4a` | Where are CNC-01 and CNC-05? |
| conversation | `kind-selected` | Is the CNC ok? |
| conversation | `timeline-stopped` | What happened to CNC-01 during the last five simulated minutes? |
| conversation | `timeline-early` | What happened to CNC-01 during the last five simulated minutes? |
| conversation | `timeline-quiet` | What happened to CNC-01 in the last 2 minutes? |
| conversation | `why-stopped` | Why was CNC-01 stopped? |
| conversation | `why-early` | Why was CNC-01 stopped? |
| conversation | `why-restarted` | Why was CNC-01 stopped? |
| conversation | `first-stopped` | When did the twin first suspect a problem with CNC-01, and what were the expected and actual temperatures? |
| conversation | `first-early` | When did the twin first suspect a problem with CNC-01, and what were the expected and actual temperatures? |
| conversation | `first-none` | When did the twin first notice a problem with CNC-03? |
| conversation | `downstream-conv01` | Which downstream assets depend on CONV-01? |
| conversation | `downstream-cnc02` | What depends on CNC-02? |
| conversation | `repair-stopped` | Which engineer is repairing CNC-01, and how long has it been down? |
| conversation | `repair-restarted` | Which engineer is repairing CNC-01, and how long has it been down? |
| conversation | `repair-early` | Which engineer is repairing CNC-01, and how long has it been down? |
| conversation | `trend-stopped` | How did the temperature of CNC-01 develop over the last 10 minutes? |
| conversation | `trend-early` | How hot is CNC-01? |
| conversation | `why-jam` | Why was CONV-01 stopped? |
| conversation | `why-worn` | Why was CNC-03 stopped? |
| conversation | `why-operator` | Why was CNC-02 stopped? |
| conversation | `silent-trend` | Show the temperature trend of CNC-02 |
| conversation | `silent-sensors` | Which readings are out of range? |
| conversation | `limits-quiet` | What are the temperature thresholds for ROBOT-01? |
| conversation | `open-orders` | Are there any open work orders? |
| conversation | `again-b` | CNC-01 |
| conversation | `again-c` | And CNC-02? |
| paraphrase | `p-gen-alert-count` | CNC number one: what's the running tally of every alarm it has ever raised in the selected run? |
| paraphrase | `p-gen-actions` | Reconstruct the sequence of interventions on CNC-01 by the digital twin, with their setting values, earliest first. |
| paraphrase | `p-d-optional-cnc-alerts` | Give a histogram of alarm counts for the five CNC machines, retaining machines that never alarmed. |
| paraphrase | `p-t-multihop-order-area` | Give the open ticket's ID, equipment identifier and the hall the equipment sits in. |
| paraphrase | `p-t-null-not-cleared` | Pull the alarm identifiers and types for records whose clearance timestamp was never populated. |
| paraphrase | `p-t-compare-over-threshold` | For every recorded alarm, including historical ones, calculate its recorded comparison value minus its trigger threshold. |
| paraphrase | `p-d-list-bearing-repaired` | Find the maintenance tickets that actually replaced a faulty bearing and identify their equipment. |
| paraphrase | `p-d-group-action-types` | Produce a frequency table of command classes for this simulation. |
| paraphrase | `p-d-window-first-five` | Before the five-minute mark from simulation start, what interventions did the digital twin command? |
| paraphrase | `p-t-latest-order-note` | Retrieve the most recent note on each maintenance ticket in this run, with its ticket ID. |
| paraphrase | `p-h-sensors-per-machine` | Hány érzékelő van az egyes robotokon? |
| paraphrase | `p-h-assembly-machines` | ¿Qué máquinas están situadas en el área de Assembly? |
| paraphrase | `p-t-path-steps` | Combien de transferts de pièce faut-il de CNC-02 jusqu'à CONV-02 ? |
| paraphrase | `p-t-count-components` | Összesen hány karbantartható alkatrésze van a gyár összes gépének? |
| paraphrase | `p-d-list-cnc-engineers` | Welche Techniker haben die Qualifikation für CNC-Arbeiten? |
| paraphrase | `p-d-latest-derated` | Who's running at a reduced pace right now? List the machines the twin has derated. |
| paraphrase | `p-d-join-assignee-qualified` | For the current open maintenance ticket, show its ID, assigned technician and required skill, plus a Boolean indicating whether the tech possesses that skill. |
| paraphrase | `p-t-runscope-critical` | ¿Cuántas alarmas de gravedad CRITICAL se registraron durante esta ejecución? |
| paraphrase | `p-d-null-no-warning` | Find instruments whose warning threshold is absent from the configuration. |
| paraphrase | `p-t-join-owner-vs-assignee` | Compare the designated machine custodian with the technician actually dispatched for each job; include machine and job IDs. |
| paraphrase | `p-h-cleared` | Alarm records that went back to normal: give each ID and the reason recorded on clearance. |
| paraphrase | `p-t-path-site` | Welchem übergeordneten Werk gehört ROBOT-01 an? |
| paraphrase | `p-d-runscope-run-info` | Quel scénario, quelle graine aléatoire et quel état d'exécution pour cette simulation ? |
| paraphrase | `p-d-multihop-alert-sensor-area` | Which distinct instruments were involved in alarms, and in what production zones are they installed? |
| novel | `n-area-counts-with-zero` | Include every factory area, even uninstrumented ones. How many sensors are installed in each? |
| novel | `n-engineer-machine-and-sensor-counts` | For each engineer, count the distinct machines they own and the total sensors attached to those machines. |
| novel | `n-both-temperature-and-vibration` | Which machines have both a temperature sensor and a vibration sensor installed? |
| novel | `n-owner-component-count` | Count all serviceable components under each technician's permanent machine responsibility. |
| novel | `n-conveyor-no-warning` | For conveyors, list the sensor IDs and the machines they monitor if their warning threshold is not configured. |
| novel | `n-normal-robot-in-assembly` | What assembly-area robots are actually running with normal health right now? |
| expanded | `x-run-clock` | What simulated second and step has this run reached? |
| expanded | `x-latest-missing-sample` | What is the latest recorded temperature sample for CNC-02, including the reading's quality and timestamp? |
| expanded | `x-cnc-downtime` | What is the cumulative downtime of each CNC machine in this run, including those with zero downtime? |
| expanded | `x-production` | How many parts have finished, been scrapped, and are still in progress in this simulation? |
| expanded | `x-engineer-state` | At the latest recorded snapshot, give each engineer's name, activity and current x and y coordinates in metres. |
| expanded | `x-buffer-state` | For every recorded buffer, how many parts are in it and what is its total capacity? |
| expanded | `x-workpieces` | List the IDs of all workpieces currently being assembled and the machine holding each part. |
| expanded | `x-average-power` | What was the average power draw in watts of CNC-02 during the first 100 simulated seconds? |
| expanded | `x-rule-evaluations` | Which rules triggered on CNC-01, at what simulated time, comparison value, threshold and hold duration? |
| expanded | `x-missing-reading-count` | How many temperature samples from CNC-02 have no recorded value in this run? |
| expanded | `x-stopped-step-count` | How many recorded machine steps did CNC-01 spend in either STOPPED or MAINTENANCE state? |
| benchmark | `gen-alert-count` | How many alerts has CNC-01 had in this run? |
| benchmark | `gen-failure-modes` | Which failure modes can affect CNC-01? |
| benchmark | `gen-robotics` | Which engineers have the robotics skill? |
| benchmark | `gen-omar` | Which machines does Omar look after? |
| benchmark | `gen-actions` | Which actions did the twin take on CNC-01, in order? |
| benchmark | `gen-confirmed` | Which work orders confirmed a cooling failure? |
| benchmark | `gen-area-sensors` | How many sensors does each area have? |
| benchmark | `gen-active-early` | Which alerts are active, with their basis? |
| benchmark | `h-feeds-conv01` | Which machines feed into CONV-01? |
| benchmark | `h-assembly-machines` | Which machines are in the Assembly area? |
| benchmark | `h-cooling-machines` | Which machines can suffer a cooling failure? |
| benchmark | `h-jam-skill` | Which skill is needed to fix a conveyor jam? |
| benchmark | `h-cooling-engineers` | Which engineers know about cooling? |
| benchmark | `h-sensors-per-machine` | How many sensors does each robot have? |
| benchmark | `h-robot01-components` | Which components does ROBOT-01 have? |
| benchmark | `h-severity-counts` | How many alerts of each severity were raised in this run? |
| benchmark | `h-cleared` | Which alerts were cleared, and why? |
| benchmark | `h-ahmed-orders` | Which work orders is Ahmed assigned to? |
| benchmark | `d-count-twin-actions` | How many times did the twin change a machine's speed, coolant or on/off state in this run? |
| benchmark | `d-count-cnc-sensors` | How many sensors are fitted to the CNCs altogether? |
| benchmark | `d-group-action-types` | How many of this run's control actions were of each kind? |
| benchmark | `d-group-sensor-kinds` | How many sensors do we have for each thing we measure? |
| benchmark | `d-filter-critical-limit` | Which sensors only trip critical above 90? |
| benchmark | `d-filter-hot-alerts` | Did any alarm in this run fire on a reading above 90? Which ones, at what reading? |
| benchmark | `d-list-cnc-engineers` | Who on the maintenance team is trained for CNC work? |
| benchmark | `d-list-bearing-repaired` | Which jobs fixed a worn bearing, and on which machine? |
| benchmark | `d-multihop-alert-sensor-area` | Which sensors set off alarms in this run, and in which part of the plant are they? |
| benchmark | `d-multihop-alerted-owner` | Who looks after the machine that has an alarm open right now? |
| benchmark | `d-path-two-down` | Which machines are exactly two stations down the line from CNC-03? |
| benchmark | `d-path-upstream` | List everything upstream of ROBOT-02, however far back. |
| benchmark | `d-optional-cnc-alerts` | How many alarms did each CNC have in this run? Show the ones with none as zero. |
| benchmark | `d-optional-engineer-orders` | How many jobs has each of the engineers got in this run, counting those with none? |
| benchmark | `d-top-two-readings` | Give me the two alarms with the biggest values in this run, biggest first. |
| benchmark | `d-distinct-temp-areas` | In which areas do we measure temperature? |
| benchmark | `d-null-no-warning` | Which sensors don't have a warning level configured? |
| benchmark | `d-window-first-five` | What did the twin do to the machines in the first five minutes of the run? |
| benchmark | `d-latest-starved` | Which machines are sitting waiting for parts at the moment? |
| benchmark | `d-compare-above-expected` | For the alarms on a hard limit, how far above the twin's predicted value was the reading? |
| benchmark | `d-join-assignee-qualified` | Who got the open job, what skill does it need, and does that person actually have it? |
| benchmark | `d-join-action-trigger` | For each thing the twin did because of an alarm, which alarm was it and how serious? |
| benchmark | `d-empty-completed` | Which repair jobs have been finished in this run? |
| benchmark | `d-runscope-ahmed-orders` | How many jobs did Ahmed get in this run? |
| benchmark | `d-latest-since` | What condition is CNC-01 in now, and since what time has it been like that? |
| benchmark | `d-latest-derated` | Which machines are being run slowed down at the moment? |
| benchmark | `d-join-order-alerts` | Which alarms is the open repair job dealing with? |
| benchmark | `d-window-cleared-late` | Which alarms only cleared after 460 seconds, and when exactly? |
| benchmark | `d-runscope-run-info` | Which scenario and seed is this run, and is it still going? |
| benchmark | `t-count-cleared` | How many of this run's alarms have gone away since? |
| benchmark | `t-count-components` | How many serviceable assemblies, like spindles, belts and motors, do all the machines have between them? |
| benchmark | `t-group-alert-kinds` | What sorts of alarm went off in this run, and how many of each? |
| benchmark | `t-filter-urgent` | Which jobs are flagged urgent, and for which machine? |
| benchmark | `t-list-current-symptom` | If a motor is drawing a lot of current, what kind of fault could that point to? |
| benchmark | `t-multihop-order-area` | Where in the plant is the machine that the open repair job is for? |
| benchmark | `t-multihop-suspected-skill` | What does the twin think is wrong, and what expertise would fixing it take? |
| benchmark | `t-path-steps` | How many hand-offs does a part make getting from CNC-02 to CONV-02? |
| benchmark | `t-path-site` | Which site does ROBOT-01 ultimately belong to? |
| benchmark | `t-optional-machining-actions` | For every machine in the machining hall, how many control actions hit it this run? Zero counts too. |
| benchmark | `t-top-operator-latest` | What were the last two things operators did, newest first? |
| benchmark | `t-distinct-alerted-machines` | Which machines raised any alarm at all in this run? |
| benchmark | `t-null-not-cleared` | Which alarms have never been cleared? |
| benchmark | `t-window-minutes-two-four` | Which alarms came up between minute 2 and minute 4 of the run? |
| benchmark | `t-latest-robots` | What is each robot doing right now, and how healthy is it? |
| benchmark | `t-compare-over-threshold` | For each alarm, by how much did the measured value overshoot its trip point? |
| benchmark | `t-join-owner-vs-assignee` | For each job, who normally looks after that machine and who was actually sent? |
| benchmark | `t-empty-operator` | List any commands that someone on the floor gave the machines by hand in this run. |
| benchmark | `t-empty-order-count` | How many repair jobs were opened in this run so far? |
| benchmark | `t-runscope-critical` | How many critical alarms were there in this run? |
| benchmark | `t-latest-since` | How is CNC-02 doing right now, is it slowed down, and since when has it been like that? |
| benchmark | `t-join-repaired-component` | Which part of the machine did the finished job fix? |
| benchmark | `t-latest-order-times` | When was the open repair job raised, and when was it last updated? |
| benchmark | `t-filter-stop-reason` | Why did the twin shut down CONV-01? |
| benchmark | `t-latest-order-note` | What's the most recent note on each repair job? |
