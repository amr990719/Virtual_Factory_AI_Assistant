# The Unity application

It shows what the backend has committed, and sends the operator's requests to it. It decides nothing itself. The project is in `unity-client/`.

![The factory, with CNC-01 selected during an advisory](images/advisory.png)

## Start

1. Start the backend, see [operations.md](operations.md#start).
2. Open `unity-client/` with Unity Editor **6000.7.1f1**, for example with `unity open unity-client`.
3. Open `Assets/Factory/Scenes/Factory.unity` and press Play.
4. To use the controls, open **Settings** in the application and enter the value of `FACTORY_ADMIN_TOKEN` from `deployment/.env`. It is kept in memory only, so it has to be entered again after a restart.

Watching needs no token. Another address can be entered in the settings, or given to a build with `-factory-url http://127.0.0.1:8000`. Other computers need `https://`.

## Use

| To do | How |
|---|---|
| Orbit, pan, zoom | Drag with the right mouse button, drag with the middle one (or WASD or the arrow keys), wheel. **Overview** or Home shows everything again |
| Select an asset | Click it on the floor, in the list or in the graph |
| See the closed loop | Choose **Cooling failure**, press the button below it, choose 10×, and select CNC-01 |
| Cause a fault in the current run | Choose the fault and its target, then **Inject** |
| Ask a question | **Assistant** tab: press a suggestion, or type and press Enter. "This machine" is the selected one, "it" the one of the last answer |
| See what an answer rests on | Open the entries below it: the query, its parameters, the rows, and up to which step they are complete |

The header and the Assistant tab always say who answers: **demo mode** (fixed rules, no language model) or **language model**. The assistant only reads. It refuses commands, also when an admin token is set. See [assistant.md](assistant.md).

Health always has a symbol and words besides its colour. A violet badge is an assumption of the twin, for example *Twin: cooling suspected*. The lights on the machines mean: green runs, amber waits or needs attention, red is stopped or critical, blue is in maintenance.

The housing of a CNC glows with its **measured** temperature. The green line in its chart is what the twin expects for this load.

## What it says when something is wrong

| Shown | Meaning |
|---|---|
| Loading | Waiting for the first state or the layout |
| Disconnected | The picture is frozen and out of date, and commands are disabled. It connects again by itself |
| The factory waits for its database | The backend runs, but has not committed a step since it started or lost its database |
| *Command*: waits for the next step | The backend has accepted the command, but decides only when the simulation goes on, for example after a pause |
| Incompatible | Backend and application have different major contract versions |
| The graph can't be shown | Neo4j is missing. Everything else goes on |
| Assistant not available | It is switched off with `AI_MODE=off` |
| No answer | The question failed, with the reason. Ask again |

## Structure

| Folder in `Assets/Factory/` | Content |
|---|---|
| `Scripts/Contract/` | The JSON contract as C# classes |
| `Scripts/Client/` | Connection, snapshot store, presentation clock, REST. Knows no Unity objects |
| `Scripts/App/` | The floor, the machines, the camera and the dashboard |
| `UI/` | Layout and styles of the dashboard |
| `Editor/` | Generates `Content/` and `Scenes/`, see [ADR 0015](adr/0015-generated-scene.md) |
| `Tests/` | Edit Mode, Play Mode and full-stack tests |

Decisions: [transport](adr/0013-unity-transport.md), [presentation clock](adr/0014-presentation-clock.md), [generated scene](adr/0015-generated-scene.md), [other choices](adr/0016-unity-project-choices.md).

## Tests and build

Either in the Editor, in **Window > General > Test Runner**, or with the [Unity CLI](https://unity.com/cli). From the folder `unity-client/`, with the Editor closed:

```
unity test . --mode EditMode
unity test . --mode PlayMode
```

With the Editor open:

```
unity command test run --mode editor
unity command test run --mode playmode --async-tests        # then: unity command test status
unity command build run --target StandaloneWindows64 --output-path Build/Windows/VirtualFactory.exe --options '["DetailedBuildReport"]' --confirm true
```

These tests use [recorded runs](../unity-client/TestData), so they need no backend. After a change to the plant, the twin or the contract, record them again from `backend/` with `uv run python tests/capture_recordings.py`.

`FullStackTests` use the real backend. They only run on request, because they **replace the current run**. Start the Compose stack and then:

```
unity command test run --mode playmode --async-tests --include-explicit true --filter FullStackTests
```
