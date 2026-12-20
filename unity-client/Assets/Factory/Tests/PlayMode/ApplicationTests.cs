using System;
using System.Collections;
using System.Collections.Generic;
using System.Linq;
using Factory.App;
using Factory.Client;
using Factory.Contract;
using NUnit.Framework;
using UnityEngine;
using UnityEngine.InputSystem;
using UnityEngine.InputSystem.LowLevel;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using UnityEngine.UIElements;
using Button = UnityEngine.UIElements.Button;
using MouseButton = UnityEngine.InputSystem.LowLevel.MouseButton;

namespace Factory.Tests
{
    /// <summary>The whole application with recorded messages in place of a backend.</summary>
    public class ApplicationTests
    {
        const string Cooling = "cooling_failure";

        FakeBackend _backend;
        FactoryBootstrap _app;

        [UnitySetUp]
        public IEnumerator SetUp()
        {
            _backend = new FakeBackend();
            FactoryBootstrap.Connect = (_, _) => _backend.AsBackend();
            yield return SceneManager.LoadSceneAsync("Factory");
            _app = UnityEngine.Object.FindAnyObjectByType<FactoryBootstrap>();
            yield return null;
        }

        [TearDown]
        public void TearDown() => FactoryBootstrap.Connect = Backend.At;

        DashboardPresenter Dashboard => _app.Dashboard;

        static IEnumerator Until(Func<bool> condition, string what, float seconds = 5)
        {
            var end = Time.realtimeSinceStartup + seconds;
            while (!condition())
            {
                if (Time.realtimeSinceStartup > end)
                    Assert.Fail("Waited in vain: " + what);
                yield return null;
            }
        }

        static IEnumerator Frames(int count)
        {
            for (var i = 0; i < count; i++)
                yield return null;
        }

        /// <summary>The steps up to this one, as after connecting, and the factory stands still.</summary>
        IEnumerator ShowStep(string scenario, int sequence, bool running = false)
        {
            _backend.Send(Fixtures.SnapshotAt(scenario, sequence));
            if (!running)
                _backend.Send(Fixtures.Status(RuntimeState.Paused));
            yield return Until(() => _app.HasMoment && _app.Moment.From.Sequence == sequence
                && _app.Moment.From.RunId.EndsWith(scenario), $"step {sequence}");
            yield return Frames(2);
        }

        /// <summary>Plays every step of the recording, so that all the events are there.</summary>
        IEnumerator Play(string scenario, int until)
        {
            _backend.Send(Fixtures.SnapshotAt(scenario, 1));
            for (var i = 2; i <= until; i++)
                _backend.Send(Fixtures.Step(scenario, i));
            _backend.Send(Fixtures.Status(RuntimeState.Paused, 1000));
            yield return Until(() => _app.HasMoment && _app.Moment.From.Sequence == until,
                $"step {until}");
            yield return Frames(2);
        }

        Button Find(string name) => Dashboard.Root.Q<Button>(name)
            ?? throw new Exception($"No button {name}");

        /// <summary>Presses it as the keyboard does. Does nothing if it is disabled or hidden.</summary>
        void Press(string name)
        {
            var button = Find(name);
            Assert.That(button.enabledInHierarchy, Is.True, name + " is enabled");
            using var submit = NavigationSubmitEvent.GetPooled();
            submit.target = button;
            button.SendEvent(submit);
        }

        string Text(string name) => Dashboard.Root.Q<Label>(name).text;

        List<string> Poses() => _app.Floor.GetComponentsInChildren<Transform>()
            .Select(t => $"{t.name} {t.position:F4} {t.rotation:F4}").ToList();

        // --- What is shown --------------------------------------------------------------------

        [UnityTest]
        public IEnumerator ItSaysWhatItIsAndWhatRuns()
        {
            yield return ShowStep(Cooling, 30);
            Assert.That(string.Join(" ", Dashboard.Root.Query<Label>().ToList().Select(l => l.text)),
                Does.Contain("Simulation-backed digital twin prototype"));
            Assert.That(Text("runValue"), Does.StartWith("Cooling failure"));
            Assert.That(Text("seedValue"), Is.EqualTo("1001"));
            Assert.That(Text("clockValue"), Is.EqualTo("00:00:30"));
            Assert.That(Text("connectionValue"), Is.EqualTo("Live, paused"));
            Assert.That(Text("graphLagValue"), Is.EqualTo("0 steps behind"));
            Assert.That(Text("aiModeValue"), Is.EqualTo("not available"));
            Assert.That(Dashboard.Chat.StatusText, Does.Contain("no assistant"));
            Assert.That(Dashboard.Banner, Is.Null);
            foreach (var machine in Fixtures.Layout.Machines)
                Assert.That(Find("asset-" + machine.AssetId), Is.Not.Null);
        }

        [UnityTest]
        public IEnumerator TheFiguresAreTheSnapshots()
        {
            yield return ShowStep(Cooling, 331);
            var production = _app.Moment.From.Snapshot.Production;
            Assert.That(Dashboard.Overview.Figure("Finished parts"),
                Is.EqualTo(production.PartsFinished.ToString()));
            Assert.That(Dashboard.Overview.Figure("Work in progress"),
                Is.EqualTo(production.WorkInProgress.ToString()));
            Assert.That(Dashboard.Overview.Figure("Throughput (parts/h)"), Is.EqualTo("348"));
            Assert.That(Dashboard.Overview.Figure("Energy (kWh)"), Is.EqualTo("2.40"));
            Assert.That(_app.Floor.Finished.Count, Is.EqualTo(production.PartsFinished));
        }

        [UnityTest]
        public IEnumerator LabelsOfMachinesDontCoverEachOther()
        {
            yield return ShowStep(Cooling, 100);
            yield return Frames(3);
            var places = Dashboard.Labels.MachineLabels;
            Assert.That(places, Has.Count.EqualTo(10));
            for (var a = 0; a < places.Count; a++)
            {
                Assert.That(places[a].width, Is.GreaterThan(20));
                for (var b = 0; b < a; b++)
                    Assert.That(places[a].Overlaps(places[b]), Is.False, $"{a} and {b}");
            }
        }

        [UnityTest]
        public IEnumerator SelectingAnAssetShowsItsReadings()
        {
            yield return ShowStep(Cooling, 100);
            Press("asset-CNC-01");
            yield return Frames(3);
            Assert.That(_app.Selection.Selected, Is.EqualTo("CNC-01"));
            Assert.That(_app.Floor.Machine("CNC-01").Selected, Is.True);
            Assert.That(_app.Floor.Machines.Count(m => m.Selected), Is.EqualTo(1));
            Assert.That(Dashboard.Asset.HealthText, Is.EqualTo("Twin: cooling suspected"));
            Assert.That(Dashboard.Labels.TextOf("CNC-01"), Does.Contain("Twin: cooling suspected"));
            var temperature = Dashboard.Asset.Charts.First(c => c.SensorId == "CNC-01-TEMP");
            Assert.That(temperature.NowText,
                Is.EqualTo(Texts.Reading(_app.Moment.From.Sensor("CNC-01-TEMP"))));
            Assert.That(temperature.ShowsExpected, Is.True);
            Assert.That(Dashboard.Asset.Charts.First(c => c.SensorId == "CNC-01-VIB").ShowsExpected,
                Is.False);
            Assert.That(_backend.Count("readings CNC-01-TEMP"), Is.EqualTo(1));
            temperature.Hover(0);
            Assert.That(temperature.TooltipText, Does.Contain("Expected").And.Contain("°C"));

            Press("asset-CONV-01");
            yield return Frames(3);
            Assert.That(Dashboard.Asset.Charts.Select(c => c.SensorId),
                Is.EquivalentTo(new[] { "CONV-01-SPEED", "CONV-01-CURRENT" }));
            Assert.That(_app.Floor.Machine("CNC-01").Selected, Is.False);
        }

        [UnityTest]
        public IEnumerator TheTimelineTellsTheWholeLoop()
        {
            yield return Play(Cooling, 480);
            foreach (LoopStep step in Enum.GetValues(typeof(LoopStep)))
                Assert.That(Dashboard.Activity.Reached(step), Is.True, step.ToString());
            Assert.That(Dashboard.Activity.AlertCount, Is.EqualTo(0));
            Assert.That(string.Join("\n", Dashboard.Activity.EventLines),
                Does.Contain("WO-0001 COMPLETED").And.Contain("restart allowed"));
        }

        [UnityTest]
        public IEnumerator MaintenanceShowsTheQueueTheEngineerAndTheInterlocks()
        {
            yield return Play(Cooling, 340);
            _app.Selection.Select("CNC-01");
            yield return Frames(2);
            Assert.That(Dashboard.Activity.AlertCount, Is.EqualTo(3));
            Assert.That(Dashboard.Activity.Reached(LoopStep.Inspection), Is.True);
            Assert.That(Dashboard.Activity.Reached(LoopStep.Repair), Is.False);
            Assert.That(Dashboard.Activity.OrderLines.Single(),
                Does.Contain("WO-0001").And.Contain("Assigned to Ahmed"));
            Assert.That(Dashboard.Activity.EngineerText("ENG-AHMED"),
                Is.EqualTo("Inspecting CNC-01 (WO-0001)"));
            var checks = Dashboard.Root.Q("restartChecks").Query<Label>().ToList();
            Assert.That(checks.Select(l => l.text), Does.Contain("Repair complete"));
        }

        [UnityTest]
        public IEnumerator EveryMachineOfEveryRecordingCanBeShown()
        {
            foreach (var (scenario, step) in new[]
                     {
                         (Cooling, 340), (Cooling, 470), ("conveyor_jam", 160), ("sensor_dropout", 110),
                     })
            {
                yield return ShowStep(scenario, step);
                foreach (var machine in Fixtures.Layout.Machines)
                {
                    _app.Selection.Select(machine.AssetId);
                    yield return null;
                }
            }
            _app.Selection.Select("CNC-02");
            yield return Frames(2);
            Assert.That(Dashboard.Asset.Charts[0].NowText, Is.EqualTo("no signal"));
            Assert.That(Dashboard.Asset.HealthText, Is.EqualTo("Health unknown"));
        }

        // --- Clock and motion -----------------------------------------------------------------

        [UnityTest]
        public IEnumerator PausingFreezesTheFactoryButNotTheCamera()
        {
            yield return ShowStep(Cooling, 50, true);
            _backend.Send(Fixtures.Step(Cooling, 51), Fixtures.Step(Cooling, 52));
            yield return Frames(2);
            var moving = Poses();
            yield return Until(() => _app.Moment.Time > 50.4, "the clock runs");
            Assert.That(Poses(), Is.Not.EqualTo(moving));

            _backend.Send(Fixtures.Status(RuntimeState.Paused));
            yield return Until(() => _app.Moment.Time >= 52, "the last step is finished");
            yield return Frames(2);
            var still = Poses();
            var camera = _app.Rig.transform.position;
            _app.Rig.Orbit(new Vector2(200, 0));
            yield return Frames(20);
            Assert.That(_app.Moment.Time, Is.EqualTo(52));
            Assert.That(Poses(), Is.EqualTo(still));
            Assert.That(_app.Rig.transform.position, Is.Not.EqualTo(camera));
            Assert.That(Time.timeScale, Is.EqualTo(1));
        }

        [UnityTest]
        public IEnumerator ALostConnectionFreezesThePictureAndSaysSo()
        {
            yield return ShowStep(Cooling, 50, true);
            _app.Selection.Select("CNC-01");
            _backend.Send(Fixtures.Step(Cooling, 51), Fixtures.Step(Cooling, 52));
            yield return Until(() => _app.Moment.Time > 50.2, "the clock runs");
            _backend.State = ConnectionState.Waiting;
            _backend.Problem = "Connection refused";
            yield return Frames(2);
            var still = Poses();
            yield return Frames(20);
            Assert.That(Poses(), Is.EqualTo(still));
            Assert.That(Dashboard.Banner, Does.Contain("Disconnected").And.Contain("Connection refused"));
            Assert.That(Text("connectionValue"), Is.EqualTo("Disconnected"));
            Assert.That(Text("graphLagValue"), Is.EqualTo("unknown"));
            Assert.That(Dashboard.Asset.Charts[0].NowText, Does.Contain("out of date"));
            Assert.That(Find("pauseButton").enabledSelf, Is.False);

            // It comes back much later, with a whole snapshot.
            _backend.State = ConnectionState.Live;
            yield return ShowStep(Cooling, 200);
            Assert.That(Dashboard.Banner, Is.Null);
            Assert.That(_app.Floor.Parts.Shown.Keys, Is.EquivalentTo(
                _app.Moment.From.Snapshot.Workpieces.Select(p => p.PartId)));
            Assert.That(_backend.Count("readings CNC-01-TEMP"), Is.EqualTo(2), "loaded again");
        }

        [UnityTest]
        public IEnumerator AStatusAloneDoesntMakeTheOldPictureCurrent()
        {
            yield return ShowStep(Cooling, 200);
            _app.Selection.Select("CNC-01");
            yield return Frames(2);
            Assert.That(Find("assetStopButton").enabledSelf, Is.True);
            _backend.State = ConnectionState.Waiting;
            yield return Frames(2);
            // The backend is back, but its database isn't, so there is no step yet.
            _backend.State = ConnectionState.Live;
            _backend.Send(Fixtures.Status(RuntimeState.WaitingForStorage));
            yield return Frames(3);
            Assert.That(_app.Moment.Live, Is.False);
            Assert.That(Dashboard.Asset.Charts[0].NowText, Does.Contain("out of date"));
            Assert.That(Find("assetStopButton").enabledSelf, Is.False);
            Assert.That(Dashboard.Banner, Does.Contain("database"));
            yield return ShowStep("conveyor_jam", 5);
            Assert.That(_app.Moment.Live, Is.True);
        }

        [UnityTest]
        public IEnumerator EarlierEventsCompleteTheTimeline()
        {
            var before = new SnapshotStore();
            for (var i = 1; i <= 330; i++)
                before.Apply(Fixtures.Step(Cooling, i));
            _backend.Earlier = before.Events.Reverse().ToList();
            yield return ShowStep(Cooling, 340);
            yield return Frames(2);
            Assert.That(Dashboard.Activity.Reached(LoopStep.Advisory), Is.True);
            Assert.That(Dashboard.Activity.Reached(LoopStep.Trip), Is.True);
            Assert.That(Dashboard.Activity.Reached(LoopStep.Repair), Is.False);
        }

        [UnityTest]
        public IEnumerator ANewLayoutReachesTheSelectedAsset()
        {
            yield return ShowStep(Cooling, 100);
            _app.Selection.Select("CNC-01");
            yield return Frames(2);
            var old = Dashboard.Asset.Charts[0];
            var example = Fixtures.Example("layout");
            var version = Fixtures.Layout.ConfigVersion;
            _backend.Layout = ContractJson.ReadLayout(example.Replace(version, "another"));
            _backend.Send(ContractJson.ReadMessage(Fixtures.Recording(Cooling)[0].Replace(version, "another")
                .Replace("recorded-", "new-")));
            yield return Until(() => _app.HasMoment && _app.Moment.From.RunId.StartsWith("new-"), "it");
            Assert.That(_app.Selection.Selected, Is.EqualTo("CNC-01"));
            Assert.That(Dashboard.Asset.Charts, Has.None.SameAs(old));
            Assert.That(Find("asset-CNC-01").ClassListContains("asset-row--selected"), Is.True);
        }

        [UnityTest]
        public IEnumerator AnUnusableLayoutIsReported()
        {
            _backend.Layout = ContractJson.ReadLayout(
                Fixtures.Example("layout").Replace("AREA-FINISHED", "AREA-ELSEWHERE"));
            LogAssert.ignoreFailingMessages = true; // the exception is logged, as it should be
            _backend.Send(Fixtures.SnapshotAt(Cooling, 10));
            yield return Until(() => Dashboard.Banner?.Contains("Can't load the layout") == true, "the banner");
            Assert.That(_app.HasMoment, Is.False);
            LogAssert.ignoreFailingMessages = false;
        }

        [UnityTest]
        public IEnumerator AGapAsksForASnapshot()
        {
            yield return ShowStep(Cooling, 50);
            _backend.Send(Fixtures.Step(Cooling, 55));
            yield return Frames(2);
            Assert.That(_backend.Resyncs, Is.EqualTo(1));
            Assert.That(_app.Moment.From.Sequence, Is.EqualTo(50));
        }

        [UnityTest]
        public IEnumerator ANewRunLeavesNothingOfTheOldOne()
        {
            yield return Play(Cooling, 340);
            _app.Selection.Select("CNC-01");
            var old = _app.Floor.Parts.Shown.Keys.ToList();
            yield return ShowStep("conveyor_jam", 5);
            var shown = _app.Moment.From.Snapshot.Workpieces.Select(p => p.PartId).ToList();
            Assert.That(_app.Floor.Parts.Shown.Keys, Is.EquivalentTo(shown));
            Assert.That(old, Is.Not.EquivalentTo(shown));
            Assert.That(UnityEngine.Object.FindObjectsByType<WorkpieceView>(),
                Has.Length.EqualTo(shown.Count));
            Assert.That(Dashboard.Activity.EventLines, Is.Empty);
            Assert.That(Dashboard.Activity.AlertCount, Is.EqualTo(0));
            Assert.That(Dashboard.Activity.Reached(LoopStep.Trip), Is.False);
            Assert.That(Text("runValue"), Does.StartWith("Conveyor jam"));
            Assert.That(_app.Selection.Selected, Is.EqualTo("CNC-01"), "the selection stays");
        }

        // --- Controls -------------------------------------------------------------------------

        [UnityTest]
        public IEnumerator TheControlsAskTheBackend()
        {
            yield return ShowStep(Cooling, 30, true);
            yield return Until(() => Find("startButton").enabledSelf, "the scenarios");
            Assert.That(Find("stepButton").enabledSelf, Is.False, "only while paused");
            Press("pauseButton");
            Assert.That(_backend.Requests, Does.Contain("pause"));
            _backend.Send(Fixtures.Status(RuntimeState.Paused));
            yield return Until(() => Find("pauseButton").text == "Resume", "paused");
            Press("stepButton");
            Press("pauseButton");
            Assert.That(_backend.Requests, Does.Contain("step").And.Contain("resume"));

            var scenario = Dashboard.Root.Q<DropdownField>("scenarioField");
            scenario.index = scenario.choices.IndexOf("Conveyor jam");
            yield return null;
            Assert.That(Dashboard.Root.Q<TextField>("seedField").value, Is.EqualTo("1005"));
            Dashboard.Root.Q<TextField>("seedField").value = "77";
            Press("startButton");
            Assert.That(_backend.LastRun.ScenarioId, Is.EqualTo("conveyor_jam"));
            Assert.That(_backend.LastRun.Seed, Is.EqualTo(77));

            Dashboard.Root.Q<TextField>("seedField").value = "x";
            Press("startButton");
            Assert.That(_backend.Count("run"), Is.EqualTo(1));
            Assert.That(Dashboard.Toasts.Latest, Does.Contain("seed"));
        }

        [UnityTest]
        public IEnumerator FaultsNameTheAssetAndTheSensor()
        {
            yield return ShowStep(Cooling, 30);
            var fault = Dashboard.Root.Q<DropdownField>("faultField");
            fault.index = fault.choices.IndexOf("Conveyor jam");
            yield return null;
            Assert.That(Dashboard.Root.Q<DropdownField>("faultTargetField").choices,
                Is.EqualTo(new[] { "CONV-01", "CONV-02" }));
            Press("faultButton");
            Assert.That(_backend.LastFault.FailureMode, Is.EqualTo("CONVEYOR_JAM"));
            Assert.That(_backend.LastFault.AssetId, Is.EqualTo("CONV-01"));
            Assert.That(_backend.LastFault.SensorId, Is.Null);
            Assert.That(_backend.LastFault.RunId, Is.EqualTo("recorded-cooling_failure"));

            fault.index = fault.choices.IndexOf("Sensor dropout");
            yield return null;
            Dashboard.Root.Q<DropdownField>("faultTargetField").value = "CNC-02-TEMP";
            Press("faultButton");
            Assert.That(_backend.LastFault.AssetId, Is.EqualTo("CNC-02"));
            Assert.That(_backend.LastFault.SensorId, Is.EqualTo("CNC-02-TEMP"));
        }

        [UnityTest]
        public IEnumerator ACommandReportsWhatTheControllerDecided()
        {
            yield return ShowStep(Cooling, 340);
            _app.Selection.Select("CNC-01");
            yield return Frames(2);
            _backend.Decision = CommandStatus.Rejected;
            Press("assetStartButton");
            Assert.That(_backend.LastCommand.Action, Is.EqualTo("StartAsset"));
            Assert.That(_backend.LastCommand.AssetId, Is.EqualTo("CNC-01"));
            yield return Until(() => Dashboard.Toasts.Latest?.Contains("refused") == true, "the answer");
            Assert.That(Dashboard.Toasts.Latest, Does.Contain("interlocks open"));
            // Only the backend changes a machine.
            Assert.That(Dashboard.Asset.HealthText, Is.EqualTo("Critical"));
        }

        [UnityTest]
        public IEnumerator ACommandIsFollowedUntilItIsDecided()
        {
            yield return ShowStep(Cooling, 340);
            _app.Selection.Select("CNC-01");
            yield return Frames(2);
            _backend.Decision = CommandStatus.Queued;
            Press("assetStartButton");
            yield return Until(() => Dashboard.Toasts.Latest?.Contains("waits") == true, "the note", 9);
            _backend.Failure = new ApiException("The backend didn't answer in time");
            yield return new WaitForSecondsRealtime(2.5f);
            _backend.Failure = null;
            _backend.Decision = CommandStatus.Rejected;
            yield return Until(() => Dashboard.Toasts.Latest.Contains("refused"), "the decision");
        }

        [UnityTest]
        public IEnumerator ACommandThatItsRunDidntDecideIsReported()
        {
            yield return ShowStep(Cooling, 340);
            _app.Selection.Select("CNC-01");
            yield return Frames(2);
            _backend.Decision = CommandStatus.Queued;
            Press("assetStartButton");
            yield return ShowStep("conveyor_jam", 5);
            yield return Until(() => Dashboard.Toasts.Latest?.Contains("the run ended") == true, "the note");
        }

        [UnityTest]
        public IEnumerator MissingReadingsAreAskedForAgain()
        {
            yield return ShowStep(Cooling, 200);
            _backend.Failure = new ApiException("The database can't be reached", 503);
            _app.Selection.Select("CNC-01");
            yield return Until(() => Text("historyNote").Contains("can't be reached"), "the note");
            _backend.Failure = null;
            yield return Until(() => Text("historyNote") == "", "the readings", 8);
            foreach (var sensor in Fixtures.Layout.Sensors.Where(s => s.AssetId == "CNC-01"))
                Assert.That(_backend.Requests, Does.Contain("readings " + sensor.SensorId));
            Assert.That(_backend.LastMaxPoints,
                Is.GreaterThan(SensorHistory.WindowS / Fixtures.Layout.StepS), "or it gets averages");
        }

        [UnityTest]
        public IEnumerator FailuresAreShown()
        {
            yield return ShowStep(Cooling, 30);
            yield return Until(() => Find("startButton").enabledSelf, "the scenarios");
            _backend.Failure = new ApiException("The backend refused the admin token", 401);
            Press("startButton");
            yield return null;
            Assert.That(Dashboard.Toasts.Latest, Does.Contain("refused the admin token"));
            Dashboard.OpenTab(1);
            _app.Selection.Select("CNC-03");
            yield return Until(() => Text("graphEmpty").Contains("can't be shown"), "the problem");
        }

        [UnityTest]
        public IEnumerator TheTokenStaysInMemoryAndAnotherServerDoesntGetIt()
        {
            yield return ShowStep(Cooling, 30);
            Press("settingsButton");
            Assert.That(Dashboard.Settings.IsOpen, Is.True);
            var token = Dashboard.Root.Q<TextField>("tokenField");
            Assert.That(token.isPasswordField, Is.True);
            token.value = "secret-of-the-first-server";
            Press("settingsApply");
            Assert.That(_app.Session.Token, Is.EqualTo("secret-of-the-first-server"));
            Assert.That(Dashboard.Settings.IsOpen, Is.False);
            Assert.That(token.value, Is.Empty);

            var first = _backend;
            _backend = new FakeBackend();
            Press("settingsButton");
            Dashboard.Root.Q<TextField>("addressField").value = "http://127.0.0.1:9999";
            Press("settingsApply");
            yield return Frames(2);
            Assert.That(first.Disposed, Is.True);
            Assert.That(_backend.Started, Is.True);
            Assert.That(_app.Session.Token, Is.Null);
            Assert.That(_app.HasMoment, Is.False);
            Assert.That(Dashboard.Banner, Is.Not.Null);
            Assert.That(UnityEngine.Object.FindObjectsByType<MachineView>(), Is.Empty);
        }

        // --- Graph ----------------------------------------------------------------------------

        [UnityTest]
        public IEnumerator TheGraphShowsTheNeighbourhoodAndItsAge()
        {
            yield return ShowStep(Cooling, 340);
            Press("graphTab");
            yield return Frames(3);
            Assert.That(_backend.Requests, Has.None.StartsWith("graph"), "nothing is selected");
            _app.Selection.Select("CNC-01");
            yield return Until(() => Dashboard.Graph.Shown != null, "the graph");
            yield return Frames(2);
            Assert.That(Dashboard.Graph.Diagram.NodeCount, Is.EqualTo(Dashboard.Graph.Shown.Nodes.Count));
            Assert.That(Dashboard.Graph.AsOfText, Is.EqualTo("As of 00:06:01 (step 361), 0 steps behind"));
            Dashboard.Graph.Diagram.Click("Alert:AL-0003");
            Assert.That(Dashboard.Graph.DetailText, Does.Contain("suspected cause > Cooling failure"));
            Dashboard.Graph.Diagram.Click("Machine:CONV-01");
            yield return null;
            Assert.That(_app.Selection.Selected, Is.EqualTo("CONV-01"));
            yield return Until(() => Dashboard.Graph.AsOfText.StartsWith("As of"), "the next graph");
            _backend.State = ConnectionState.Waiting;
            yield return Frames(2);
            Assert.That(Dashboard.Graph.AsOfText, Does.Contain("old picture"));
        }

        [UnityTest]
        public IEnumerator AnAnswerThatComesTooLateIsNotShown()
        {
            yield return ShowStep(Cooling, 100);
            Press("graphTab");
            _backend.Hold("graph CNC-01");
            _app.Selection.Select("CNC-01");
            yield return Until(() => _backend.Count("graph CNC-01") == 1, "the first request");
            _app.Selection.Select("CNC-02");
            yield return Until(() => Dashboard.Graph.Shown != null, "the second graph");
            var shown = Dashboard.Graph.Shown;
            Assert.That(shown.Nodes.Select(n => n.NodeId), Does.Contain("Machine:CNC-02"));
            _backend.Release("graph CNC-01");
            yield return Frames(5);
            Assert.That(Dashboard.Graph.Shown, Is.SameAs(shown));
        }

        // --- Mouse ----------------------------------------------------------------------------

        [UnityTest]
        public IEnumerator EveryAssetIsFoundUnderItsOwnPicture()
        {
            yield return ShowStep(Cooling, 30);
            foreach (var machine in _app.Floor.Machines)
            {
                _app.Selection.Focus(machine.AssetId);
                yield return CameraAtRest();
                // Robots stand in front of a part of the second conveyor, so try along its length.
                var box = machine.GetComponent<Collider>().bounds;
                var places = new[] { 0f, -0.35f, 0.35f }.Select(along => _app.Rig.Camera
                    .WorldToScreenPoint(box.center + Vector3.right * along * box.size.x)).ToList();
                Assert.That(places.Select(p => _app.Selection.AssetAt(p)),
                    Does.Contain(machine.AssetId));
                if (machine is not ConveyorView)
                    Assert.That(_app.Selection.AssetAt(places[0]), Is.EqualTo(machine.AssetId));
                Assert.That(_app.Rig.IsOverInterface(places[0]), Is.False, "nothing covers it");
            }
            Assert.That(_app.Rig.IsOverInterface(new Vector2(10, Screen.height / 2f)), Is.True);
        }

        [UnityTest]
        public IEnumerator TheMouseSelectsOnTheFloorAndPressesButtons()
        {
            yield return ShowStep(Cooling, 30);
            _app.Selection.Focus("CNC-02");
            yield return CameraAtRest();
            var target = _app.Rig.Camera.WorldToScreenPoint(
                _app.Floor.Machine("CNC-02").GetComponent<Collider>().bounds.center);
            Assert.That(_app.Selection.AssetAt(target), Is.EqualTo("CNC-02"), "before the click");
            _app.Selection.Select(null);
            var mouse = InputSystem.AddDevice<Mouse>("Test mouse");
            var settings = InputSystem.settings.editorInputBehaviorInPlayMode;
            var background = InputSystem.settings.backgroundBehavior;
            InputSystem.settings.editorInputBehaviorInPlayMode =
                InputSettings.EditorInputBehaviorInPlayMode.AllDeviceInputAlwaysGoesToGameView;
            // Otherwise the mouse is switched off whenever the Game view loses the focus.
            InputSystem.settings.backgroundBehavior = InputSettings.BackgroundBehavior.IgnoreFocus;
            if (!mouse.enabled)
                InputSystem.EnableDevice(mouse);
            try
            {
                yield return Click(mouse, target);
                var now = _app.Rig.Camera.WorldToScreenPoint(
                    _app.Floor.Machine("CNC-02").GetComponent<Collider>().bounds.center);
                Assert.That(_app.Selection.Selected, Is.EqualTo("CNC-02"),
                    $"at {target}, now {now}, under it {_app.Selection.AssetAt(target)}, " +
                    $"interface {_app.Rig.IsOverInterface(target)}, mouse {mouse.position.ReadValue()} " +
                    $"enabled {mouse.enabled}, focused {Application.isFocused}, " +
                    $"current {Mouse.current?.name}, screen {Screen.width}x{Screen.height}, " +
                    $"devices {string.Join(",", InputSystem.devices.Select(d => d.name))}");

                // UI Toolkit ignores the devices while the Editor isn't focused, which a test can't
                // control. So the click goes to the panel, at the place where the button is.
                var button = Find("asset-ROBOT-01").worldBound.center;
                foreach (var type in new[] { EventType.MouseDown, EventType.MouseUp })
                {
                    var click = new Event { type = type, mousePosition = button, button = 0, clickCount = 1 };
                    using (EventBase pointer = type == EventType.MouseDown
                               ? PointerDownEvent.GetPooled(click) : PointerUpEvent.GetPooled(click))
                        Dashboard.Root.panel.visualTree.SendEvent(pointer);
                    yield return null;
                }
                Assert.That(_app.Selection.Selected, Is.EqualTo("ROBOT-01"));
            }
            finally
            {
                InputSystem.settings.editorInputBehaviorInPlayMode = settings;
                InputSystem.settings.backgroundBehavior = background;
                InputSystem.RemoveDevice(mouse);
            }
        }

        /// <summary>Until the camera has arrived, however long a picture takes.</summary>
        IEnumerator CameraAtRest()
        {
            var camera = _app.Rig.Camera.transform;
            var before = camera.position;
            var still = 0;
            yield return Until(() =>
            {
                still = Vector3.Distance(camera.position, before) < 0.001f ? still + 1 : 0;
                before = camera.position;
                return still >= 3;
            }, "the camera");
        }

        static IEnumerator Click(Mouse mouse, Vector2 position)
        {
            foreach (var pressed in new[] { false, true, false })
            {
                mouse.MakeCurrent();
                InputSystem.QueueStateEvent(mouse, new MouseState { position = position }
                    .WithButton(MouseButton.Left, pressed));
                yield return Frames(2);
            }
        }

        // --- Lifecycle ------------------------------------------------------------------------

        [UnityTest]
        public IEnumerator LeavingTheSceneClosesTheConnection()
        {
            yield return ShowStep(Cooling, 30);
            var first = _backend;
            _backend = new FakeBackend();
            yield return SceneManager.LoadSceneAsync("Factory");
            yield return null;
            Assert.That(first.Disposed, Is.True);
            Assert.That(_backend.Started, Is.True);
        }

        [UnityTest]
        public IEnumerator BeforeTheFirstStepItSaysWhatItWaitsFor()
        {
            yield return Frames(2);
            Assert.That(Dashboard.Banner, Does.Contain("Loading"));
            _backend.State = ConnectionState.Incompatible;
            _backend.Problem = "The backend uses contract 2.0";
            yield return Frames(2);
            Assert.That(Dashboard.Banner, Does.Contain("Incompatible").And.Contain("2.0"));
        }
    }
}
