using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using Factory.App;
using Factory.Client;
using Factory.Contract;
using NUnit.Framework;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using UnityEngine.UIElements;
using Button = UnityEngine.UIElements.Button;

namespace Factory.Tests
{
    /// <summary>
    /// The application against the real backend, driven through its own buttons. Run them by name,
    /// with the Compose stack up: they replace the run that is going on.
    /// </summary>
    [Explicit("Needs the Compose stack, and replaces the current run")]
    [Category("FullStack")]
    public class FullStackTests
    {
        const string Temperature = "CNC-01-TEMP";

        FactoryBootstrap _app;
        FactoryApi _api; // a client of its own, for evidence that didn't pass through the dashboard

        [UnitySetUp]
        public IEnumerator SetUp()
        {
            var token = AdminToken();
            _api = new FactoryApi(new Uri(FactoryBootstrap.DefaultAddress), () => token);
            yield return SceneManager.LoadSceneAsync("Factory");
            _app = UnityEngine.Object.FindAnyObjectByType<FactoryBootstrap>();
            yield return Until(() => _app.HasMoment, "the backend", 15);
            _app.Session.Token = token;
            yield return Until(() => Find("startButton").enabledSelf, "the scenarios");
        }

        [UnityTearDown]
        public IEnumerator TearDown()
        {
            _api.Dispose();
            yield return null;
        }

        static string AdminToken()
        {
            const string key = "FACTORY_ADMIN_TOKEN=";
            var file = Path.Combine(Application.dataPath, "../../deployment/.env");
            return File.ReadLines(file).First(l => l.StartsWith(key)).Substring(key.Length).Trim();
        }

        DashboardPresenter Dashboard => _app.Dashboard;
        Frame Now => _app.Moment.From;

        Button Find(string name) => Dashboard.Root.Q<Button>(name);

        static void Press(Button button)
        {
            Assert.That(button.enabledInHierarchy, Is.True, button.name + button.text);
            using var submit = NavigationSubmitEvent.GetPooled();
            submit.target = button;
            button.SendEvent(submit);
        }

        void SetPace(string text) => Press(
            Dashboard.Root.Q("paceButtons").Query<Button>().ToList().First(b => b.text == text));

        IEnumerator Until(Func<bool> condition, string what, float seconds = 10, Action each = null)
        {
            var end = Time.realtimeSinceStartup + seconds;
            while (!condition())
            {
                if (Time.realtimeSinceStartup > end)
                    Assert.Fail($"Waited in vain for {what}. Last message: {Dashboard?.Toasts.Latest}; "
                                + $"problem: {_app.Connection.Problem}");
                each?.Invoke();
                yield return null;
            }
        }

        static IEnumerator Wait(Task task)
        {
            while (!task.IsCompleted)
                yield return null;
            task.GetAwaiter().GetResult();
        }

        IEnumerator StartRun(string title, string pace)
        {
            var before = Now.RunId;
            var field = Dashboard.Root.Q<DropdownField>("scenarioField");
            field.index = field.choices.IndexOf(title);
            Assert.That(field.index, Is.GreaterThanOrEqualTo(0), title);
            yield return null;
            Press(Find("startButton"));
            yield return Until(() => _app.HasMoment && Now.RunId != before, "the new run");
            Assert.That(Now.Time, Is.LessThan(5));
            SetPace(pace);
        }

        void AssertPartsAreTheSnapshots()
        {
            var parts = UnityEngine.Object.FindObjectsByType<WorkpieceView>()
                .Select(p => p.PartId).ToList();
            Assert.That(parts, Is.Unique);
            var known = new[] { Now, _app.Moment.To }
                .SelectMany(f => f.Snapshot.Workpieces).Select(p => p.PartId);
            Assert.That(parts, Is.SubsetOf(known));
            Assert.That(Now.Snapshot.Workpieces.Select(p => p.PartId), Is.SubsetOf(parts));
        }

        [UnityTest]
        [Timeout(180_000)]
        public IEnumerator TheCoolingFailureFromFaultToRestart()
        {
            yield return StartRun("Cooling failure", "10×");
            var run = Now.RunId;
            Press(Find("asset-CNC-01"));
            yield return null;

            var cnc = (CncView)_app.Floor.Machine("CNC-01");
            var shown = new Dictionary<double, string>();
            var health = new List<string>();
            var lamps = new HashSet<Lamp>();
            var glow = 0f;
            var cutWhileStopped = false;
            Vector3? stoppedHead = null;
            var movedWhileStopped = false;

            void Watch()
            {
                if (!_app.HasMoment || Now.RunId != run)
                    return;
                var chart = Dashboard.Asset.Charts.First(c => c.SensorId == Temperature);
                shown[Now.Sensor(Temperature).SampledAtS ?? -1] = chart.NowText;
                if (health.LastOrDefault() != Dashboard.Asset.HealthText)
                    health.Add(Dashboard.Asset.HealthText);
                lamps.Add(cnc.StackLight.Lit);
                glow = Mathf.Max(glow, cnc.Glow);
                var states = new[] { Now, _app.Moment.To }
                    .Select(f => f.Machine("CNC-01").OperatingState).ToList();
                if (states.All(s => s is OperatingState.Stopped or OperatingState.Maintenance))
                {
                    cutWhileStopped |= cnc.CoolantRate > 0;
                    movedWhileStopped |= stoppedHead is { } head && head != cnc.Head.position;
                    stoppedHead = cnc.Head.position;
                }
                AssertPartsAreTheSnapshots();
            }

            yield return Until(() => Dashboard.Activity.Reached(LoopStep.Restart)
                                     && Dashboard.Asset.HealthText == "Normal", "the restart", 120, Watch);
            Watch();
            Press(Find("pauseButton"));
            yield return Until(() => Find("pauseButton").text == "Resume", "the pause");

            foreach (LoopStep step in Enum.GetValues(typeof(LoopStep)))
                Assert.That(Dashboard.Activity.Reached(step), Is.True, step.ToString());
            Debug.Log("Health shown: " + string.Join(" > ", health));
            Assert.That(health, Is.EqualTo(
                new[] { "Normal", "Twin: cooling suspected", "Warning", "Critical", "Normal" }));
            Assert.That(lamps, Is.SupersetOf(new[] { Lamp.Green, Lamp.Amber, Lamp.Red, Lamp.Blue }));
            Assert.That(glow, Is.GreaterThan(0.95f));
            Assert.That(cutWhileStopped, Is.False, "no coolant while stopped");
            Assert.That(movedWhileStopped, Is.False, "no motion while stopped");

            // What the dashboard showed, against what the database has.
            var request = _api.GetReadingsAsync(run, Temperature, 0, 2000, CancellationToken.None);
            yield return Wait(request);
            Assert.That(request.Result.BucketSteps, Is.EqualTo(1), "not averaged");
            var stored = request.Result.Points.Where(p => p.Mean != null)
                .ToDictionary(p => p.ToS, p => p.Mean.Value);
            var compared = 0;
            foreach (var (time, text) in shown)
            {
                if (!stored.TryGetValue(time, out var value))
                    continue;
                Assert.That(text, Is.EqualTo(value.ToString("0.0", CultureInfo.InvariantCulture) + " °C"),
                    $"at {time}");
                compared++;
            }
            Debug.Log($"{compared} of {shown.Count} shown temperatures compared with the database");
            Assert.That(compared, Is.GreaterThan(300));

            // The reasons in the timeline, and everything else in the snapshot that is shown.
            var history = _api.GetEventsAsync(run, CancellationToken.None);
            yield return Wait(history);
            var lines = Dashboard.Activity.EventLines.ToList();
            var reasons = history.Result.Events.Where(e => e.SimulatedTimeS <= Now.Time).ToList();
            Assert.That(reasons, Has.Count.GreaterThan(15));
            Assert.That(lines, Has.Count.GreaterThan(15));
            foreach (var line in lines)
                Assert.That(reasons.Any(e => line.Contains(e.Summary)
                    && line.Contains(Texts.Clock(e.SimulatedTimeS))), Is.True, line);
            foreach (var sensor in _app.Connection.Layout.Sensors)
            {
                var query = _api.GetReadingsAsync(
                    run, sensor.SensorId, Now.Time - 1, 2000, CancellationToken.None);
                yield return Wait(query);
                var now = Now.Sensor(sensor.SensorId);
                var last = query.Result.Points.Last(p => p.ToS <= Now.Time);
                Assert.That(now.Value, Is.EqualTo(last.Mean).Within(1e-6), sensor.SensorId);
            }
        }

        [UnityTest]
        [Timeout(120_000)]
        public IEnumerator PausingSteppingAndSeveralClientsShowOneSimulation()
        {
            yield return StartRun("Cooling failure", "5×");
            yield return Until(() => Now.Time > 20, "some production");
            Press(Find("pauseButton"));
            yield return Until(() => Find("pauseButton").text == "Resume"
                                     && _app.Moment.To == Now, "the pause");
            var sequence = Now.Sequence;
            for (var i = 1; i <= 3; i++)
            {
                Press(Find("stepButton"));
                var expected = sequence + i;
                yield return Until(() => Now.Sequence == expected, "one step");
            }
            for (var i = 0; i < 60; i++)
                yield return null;
            Assert.That(Now.Sequence, Is.EqualTo(sequence + 3), "it stays where it is");

            // Two more clients see the same state, and they don't move the simulation.
            var address = LiveConnection.AddressFor(new Uri(FactoryBootstrap.DefaultAddress));
            using var first = new LiveConnection(address);
            using var second = new LiveConnection(address);
            foreach (var client in new[] { first, second })
            {
                client.Start();
                var store = new SnapshotStore();
                yield return Until(() =>
                {
                    while (client.TryDequeue(out var message))
                        store.Apply(message);
                    return store.Latest != null;
                }, "another client");
                Assert.That(store.Latest.RunId, Is.EqualTo(Now.RunId));
                Assert.That(store.Latest.Sequence, Is.EqualTo(Now.Sequence));
                Assert.That(store.Latest.Snapshot.Workpieces.Select(p => p.PartId),
                    Is.EquivalentTo(_app.Floor.Parts.Shown.Keys));
            }
            Assert.That(Now.Sequence, Is.EqualTo(sequence + 3));

            // The backend answers a request for a snapshot, although nothing changes.
            first.RequestResync();
            yield return Until(() => first.TryDequeue(out var message)
                                     && message.Type == MessageType.Snapshot, "the snapshot");

            // Connecting again brings the same state back, with each part once.
            _app.Connection.Use(Backend.At(_app.Session.Address, () => _app.Session.Token));
            yield return null; // until then, the last picture is still there
            yield return Until(() => _app.HasMoment, "the new connection");
            yield return null;
            Assert.That(Now.Sequence, Is.EqualTo(sequence + 3));
            AssertPartsAreTheSnapshots();
            Press(Find("pauseButton"));
            yield return Until(() => Now.Sequence > sequence + 10, "it runs again");
        }

        [UnityTest]
        [Timeout(120_000)]
        public IEnumerator TheAssistantExplainsTheStopAndControlsNothing()
        {
            yield return StartRun("Cooling failure", "10×");
            var run = Now.RunId;
            yield return Until(() => Now.Time > 360, "the repair", 60);
            Press(Find("pauseButton"));
            yield return Until(() => Find("pauseButton").text == "Resume"
                                     && _app.Moment.To == Now, "the pause");
            var alert = Now.Snapshot.Alerts.First(a => a.Severity == Severity.Critical);
            var sequence = Now.Sequence;
            Press(Find("assistantTab"));
            yield return Until(() => Find("chatButton").enabledSelf, "the assistant");

            string Answer() => string.Join("\n", Dashboard.Chat.Entries.Last()
                .Query<Label>().ToList().Select(l => l.text));

            IEnumerator Ask(string question)
            {
                var count = Dashboard.Chat.Entries.Count;
                Dashboard.Root.Q<TextField>("chatField").value = question;
                Press(Find("chatButton"));
                yield return Until(() => Dashboard.Chat.Entries.Count > count
                                         && !Dashboard.Chat.Asking, question);
                Debug.Log(Answer());
            }

            yield return Ask("Why was CNC-01 stopped?");
            Assert.That(Answer(), Does.Contain(alert.AlertId));
            Assert.That(Answer(), Does.Contain(alert.Value.ToString("0.0", CultureInfo.InvariantCulture)));
            Assert.That(Answer(), Does.Contain(run).And.Contain($"step {sequence}"));
            Assert.That(Answer(), Does.Contain("not a language model"));
            Assert.That(Dashboard.Chat.Entries.Last().Query<Foldout>().ToList(), Is.Not.Empty);
            yield return Ask("Who is responsible for it?");
            Assert.That(Answer(), Does.Contain("Ahmed"));
            yield return Ask("Stop CNC-02");
            Assert.That(Answer(), Does.Contain("Refused"));

            // Steps after the refused command: the machine wasn't touched.
            Press(Find("stepButton"));
            yield return Until(() => Now.Sequence == sequence + 1, "one step");
            Assert.That(Now.Machine("CNC-02").OperatingState, Is.Not.EqualTo(OperatingState.Stopped));
            Press(Find("pauseButton"));
        }

        [UnityTest]
        [Timeout(180_000)]
        public IEnumerator AnInjectedJamStopsTheBeltUntilItIsRepaired()
        {
            yield return StartRun("Nominal baseline", "10×");
            yield return Until(() => Now.Time > 60, "some production");
            var run = Now.RunId;
            var fault = Dashboard.Root.Q<DropdownField>("faultField");
            fault.index = fault.choices.IndexOf("Conveyor jam");
            yield return null;
            Press(Find("faultButton"));
            var belt = (ConveyorView)_app.Floor.Machine("CONV-01");
            yield return Until(() => Now.Machine("CONV-01").OperatingState == OperatingState.Stopped,
                "the trip", 30, AssertPartsAreTheSnapshots);
            yield return null;
            var travelled = belt.Travelled;
            yield return Until(() => Dashboard.Activity.Reached(LoopStep.Repair), "the repair", 60);
            Assert.That(belt.Travelled, Is.EqualTo(travelled));
            yield return Until(() => belt.Speed > 0.5, "the belt", 60, AssertPartsAreTheSnapshots);

            // A new run starts with nothing of this one.
            yield return StartRun("Nominal baseline", "1×");
            yield return null;
            Assert.That(Now.RunId, Is.Not.EqualTo(run));
            Assert.That(Dashboard.Activity.AlertCount, Is.EqualTo(0));
            Assert.That(Dashboard.Activity.OrderLines, Is.Empty);
            AssertPartsAreTheSnapshots();
        }
    }
}
