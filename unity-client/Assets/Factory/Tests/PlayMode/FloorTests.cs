using System.Collections;
using System.Collections.Generic;
using System.Linq;
using Factory.App;
using Factory.Client;
using Factory.Contract;
using Newtonsoft.Json.Linq;
using NUnit.Framework;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;

namespace Factory.Tests
{
    /// <summary>Recorded steps on the floor of the real scene, without a clock in between.</summary>
    public class FloorTests
    {
        FactoryFloor _floor;

        [UnitySetUp]
        public IEnumerator SetUp()
        {
            // Nothing is ever sent, so the application itself leaves the floor alone.
            FactoryBootstrap.Connect = (_, _) => new FakeBackend().AsBackend();
            yield return SceneManager.LoadSceneAsync("Factory");
            yield return null;
            _floor = Object.FindAnyObjectByType<FactoryFloor>();
            _floor.Build(Fixtures.Layout);
        }

        [TearDown]
        public void TearDown() => FactoryBootstrap.Connect = Backend.At;

        static Frame Frame(string scenario, int sequence) =>
            new(Fixtures.Step(scenario, sequence).Snapshot);

        void Show(Frame from, Frame to, double alpha, double delta = 0.1) => _floor.Render(
            new Moment(from, to, from.Time + alpha * ((to ?? from).Time - from.Time), delta, true));

        void Show(string scenario, int sequence, double alpha = 0.5) =>
            Show(Frame(scenario, sequence), Frame(scenario, sequence + 1), alpha);

        [UnityTest]
        public IEnumerator TheLayoutsTenAssetsStandWhereItSays()
        {
            var layout = Fixtures.Layout;
            Assert.That(_floor.Machines.Select(m => m.AssetId),
                Is.EqualTo(layout.Machines.Select(m => m.AssetId)));
            Assert.That(_floor.Machines, Has.Count.EqualTo(10));
            foreach (var machine in layout.Machines)
            {
                var place = _floor.Machine(machine.AssetId).transform.position;
                Assert.That(Vector3.Distance(place, FloorSpace.World(machine.Position)),
                    Is.LessThan(0.01f), machine.AssetId);
            }
            Assert.That(_floor.Areas.Select(a => a.DisplayName), Does.Contain("Maintenance Room"));
            Assert.That(_floor.Engineers, Has.Count.EqualTo(3));
            yield return null;
        }

        [UnityTest]
        public IEnumerator ThePartsOnTheFloorAreExactlyTheBackends()
        {
            foreach (var scenario in new[] { "cooling_failure", "conveyor_jam" })
            {
                _floor.ClearRun();
                var count = Fixtures.Recording(scenario).Count;
                var most = 0;
                var from = Frame(scenario, 1);
                for (var i = 2; i <= count; i++)
                {
                    var to = Frame(scenario, i);
                    Show(from, to, 0);
                    Assert.That(_floor.Parts.Shown.Keys.Except(Ids(from)).Except(Ids(to)), Is.Empty);
                    Assert.That(Ids(from).Except(_floor.Parts.Shown.Keys), Is.Empty);
                    Show(from, to, 0.5);
                    Assert.That(_floor.Parts.Shown.Keys, Is.EquivalentTo(Ids(from).Union(Ids(to))));
                    foreach (var (id, view) in _floor.Parts.Shown)
                        Assert.That(view.PartId, Is.EqualTo(id));
                    most = Mathf.Max(most, _floor.Parts.Shown.Count);
                    from = to;
                }
                Assert.That(_floor.Parts.ObjectCount, Is.LessThanOrEqualTo(most + 1),
                    "objects are reused");
            }
            var active = Object.FindObjectsByType<WorkpieceView>();
            Assert.That(active.Select(p => p.PartId), Is.Unique);
            Assert.That(active, Has.Length.EqualTo(_floor.Parts.Shown.Count));
            yield return null;
        }

        static IEnumerable<string> Ids(Frame frame) =>
            frame.Snapshot.Workpieces.Select(p => p.PartId);

        [UnityTest]
        public IEnumerator PartsTravelWithoutJumping()
        {
            // Ten pictures per step. The fastest motion is the gantry's: 16 m to CNC-05 in 60% of
            // the 3 s of loading, which is 13.3 m/s in the middle, or 1.33 m per picture.
            // In the jam, CNC-02 has to wait with a finished part.
            foreach (var scenario in new[] { "cooling_failure", "conveyor_jam" })
            {
                _floor.ClearRun();
                var before = new Dictionary<string, Vector3>();
                var from = Frame(scenario, 1);
                for (var i = 2; i <= 400; i++)
                {
                    var to = Frame(scenario, i);
                    for (var alpha = 0.0; alpha < 1; alpha += 0.1)
                    {
                        Show(from, to, alpha);
                        foreach (var (id, view) in _floor.Parts.Shown)
                        {
                            if (before.TryGetValue(id, out var last))
                                Assert.That(Vector3.Distance(last, view.transform.position),
                                    Is.LessThan(1.4f), $"{scenario} {id} at {from.Time + alpha:0.0}");
                            before[id] = view.transform.position;
                        }
                    }
                    from = to;
                }
            }
            yield return null;
        }

        [UnityTest]
        public IEnumerator AMachineHoldsThePartOfItsCycle()
        {
            var held = 0;
            for (var i = 60; i < 120; i++)
            {
                Show("cooling_failure", i);
                foreach (var robot in _floor.Machines.OfType<RobotView>())
                {
                    if (robot.Point.Phase != "TRANSFER")
                        continue;
                    var part = _floor.Parts.Shown[robot.Point.PartId];
                    var grip = robot.Wrist.position + Vector3.down * RobotView.WristToPart;
                    Assert.That(Vector3.Distance(part.transform.position, grip), Is.LessThan(0.02f),
                        $"{robot.AssetId} at {i}");
                    held++;
                }
            }
            Assert.That(held, Is.GreaterThan(3));
            yield return null;
        }

        [UnityTest]
        public IEnumerator ATripStopsTheMachineAndNothingElse()
        {
            string Pose(MachineView view) => string.Join(" ", view.GetComponentsInChildren<Transform>()
                .Select(t => $"{t.position:F3}{t.rotation:F3}"));
            Show("cooling_failure", 325, 0.2);
            var stopped = Pose(_floor.Machine("CNC-01"));
            var other = Pose(_floor.Machine("CNC-02"));
            Assert.That(_floor.Machine("CNC-01").StackLight.Lit, Is.EqualTo(Lamp.Blue).Or.EqualTo(Lamp.Red));
            Show("cooling_failure", 330, 0.8);
            Assert.That(Pose(_floor.Machine("CNC-01")), Is.EqualTo(stopped));
            Assert.That(Pose(_floor.Machine("CNC-02")), Is.Not.EqualTo(other));
            yield return null;
        }

        [UnityTest]
        public IEnumerator TheHousingGlowsWithTheMeasuredTemperature()
        {
            var hot = (CncView)_floor.Machine("CNC-01");
            var normal = (CncView)_floor.Machine("CNC-02");
            Show("cooling_failure", 20);
            Assert.That(hot.Glow, Is.LessThan(0.3f));
            var cool = Redness(hot);
            Show("cooling_failure", 308);
            Assert.That(hot.Glow, Is.GreaterThan(0.95f));
            Assert.That(normal.Glow, Is.LessThan(0.3f));
            // The number alone isn't enough: the material has to show it.
            Assert.That(Redness(hot), Is.GreaterThan(cool + 0.1f));
            Assert.That(Redness(normal), Is.EqualTo(cool).Within(0.05f));
            yield return null;
        }

        /// <summary>How much more red than blue there is in a picture of this machine, 0 to 1.</summary>
        static float Redness(MachineView machine)
        {
            const int size = 64;
            var camera = new GameObject("Test camera").AddComponent<Camera>();
            var target = RenderTexture.GetTemporary(size, size, 24);
            var picture = new Texture2D(size, size, TextureFormat.RGB24, false);
            var active = RenderTexture.active;
            try
            {
                var centre = machine.transform.position + Vector3.up * 0.8f;
                camera.transform.position = centre + new Vector3(0, 2.5f, -3);
                camera.transform.LookAt(centre);
                camera.fieldOfView = 35;
                camera.targetTexture = target;
                camera.Render();
                RenderTexture.active = target;
                picture.ReadPixels(new Rect(0, 0, size, size), 0, 0);
                return picture.GetPixels().Average(p => p.r - p.b);
            }
            finally
            {
                RenderTexture.active = active;
                camera.targetTexture = null;
                RenderTexture.ReleaseTemporary(target);
                Object.DestroyImmediate(picture);
                Object.DestroyImmediate(camera.gameObject);
            }
        }

        [UnityTest]
        public IEnumerator TheCoolantFollowsTheCommandedFlow()
        {
            var cnc = (CncView)_floor.Machine("CNC-01");
            float Highest(int first, int last)
            {
                var most = 0f;
                for (var i = first; i <= last; i++)
                {
                    Show("cooling_failure", i);
                    most = Mathf.Max(most, cnc.CoolantRate);
                }
                return most;
            }
            Assert.That(Highest(60, 120), Is.EqualTo(1).Within(1e-4));
            Assert.That(Highest(160, 300), Is.EqualTo(1.2f).Within(1e-4), "boosted with the derating");
            Assert.That(Highest(315, 460), Is.EqualTo(0), "nothing is cut after the trip");
            Assert.That(cnc.DropletsShown, Is.EqualTo(0));
            yield return null;
        }

        [UnityTest]
        public IEnumerator AJamStopsTheBeltAndFillsTheQueuesBeforeIt()
        {
            var belt = (ConveyorView)_floor.Machine("CONV-01");
            Show("conveyor_jam", 60);
            Assert.That(belt.Speed, Is.EqualTo(0.6).Within(0.05));
            for (var i = 140; i < 150; i++)
                Show("conveyor_jam", i);
            var travelled = belt.Travelled;
            Show("conveyor_jam", 200);
            Assert.That(belt.Speed, Is.EqualTo(0));
            Assert.That(belt.Travelled, Is.EqualTo(travelled));
            int Waiting(int step) => Frame("conveyor_jam", step).Snapshot.Buffers
                .Where(b => b.BufferId.StartsWith("CNC")).Sum(b => b.Count);
            Assert.That(Waiting(215), Is.GreaterThan(Waiting(100)));
            var onChutes = _floor.Parts.Shown.Values.Count(p => p.Stage == PartStage.CncOutput);
            Assert.That(onChutes, Is.EqualTo(Frame("conveyor_jam", 200).Snapshot.Buffers
                .Where(b => b.BufferId.StartsWith("CNC")).Sum(b => b.Count)));
            Show("conveyor_jam", 260);
            Assert.That(belt.Speed, Is.EqualTo(0.6).Within(0.05), "it runs again after the repair");
            yield return null;
        }

        [UnityTest]
        public IEnumerator WithoutASpeedReadingTheBeltStillStopsWithItsConveyor()
        {
            var belt = (ConveyorView)_floor.Machine("CONV-01");
            Show("conveyor_jam", 60);
            Assert.That(belt.Speed, Is.GreaterThan(0.5));
            // The recorded stop, as if the speed sensor had failed before it.
            var step = JObject.Parse(Fixtures.Recording("conveyor_jam")[149]);
            step["snapshot"]!["sensors"]!.First(s => (string)s["sensor_id"] == "CONV-01-SPEED")["value"] = null;
            var frame = new Frame(ContractJson.ReadMessage(step.ToString()).Snapshot);
            Show(frame, frame, 0);
            Assert.That(belt.Speed, Is.Zero);
            yield return null;
        }

        [UnityTest]
        public IEnumerator AScrappedPartDisappearsWhereItWas()
        {
            var from = Frame("cooling_failure", 100);
            var id = from.Machine("CNC-01").PartId;
            Assert.That(id, Is.Not.Null);
            var step = JObject.Parse(Fixtures.Recording("cooling_failure")[100]);
            step["snapshot"]!["workpieces"]!.First(p => (string)p["part_id"] == id).Remove();
            var to = new Frame(ContractJson.ReadMessage(step.ToString()).Snapshot);
            Show(from, to, 0);
            var place = _floor.Parts.Shown[id].transform.position;
            Show(from, to, 0.9);
            Assert.That(Vector3.Distance(_floor.Parts.Shown[id].transform.position, place),
                Is.LessThan(0.01f));
            Show(to, to, 0);
            Assert.That(_floor.Parts.Shown.Keys, Does.Not.Contain(id));
            yield return null;
        }

        [UnityTest]
        public IEnumerator TheEngineerWalksInspectsAndRepairs()
        {
            var ahmed = _floor.Engineers.First(e => e.EngineerId == "ENG-AHMED");
            var home = FloorSpace.World(Fixtures.Layout.Engineers[0].Home);
            var service = FloorSpace.World(Fixtures.Layout.Machines[0].ServicePoint);
            Show("cooling_failure", 100);
            Assert.That(Vector3.Distance(ahmed.transform.position, home), Is.LessThan(0.01f));
            Show("cooling_failure", 315);
            Assert.That(ahmed.Phase, Is.EqualTo(EngineerPhase.WalkingToAsset));
            Assert.That(Vector3.Distance(ahmed.transform.position, home), Is.GreaterThan(1));
            Show("cooling_failure", 340);
            Assert.That(ahmed.Phase, Is.EqualTo(EngineerPhase.Inspecting));
            Assert.That(Vector3.Distance(ahmed.transform.position, service), Is.LessThan(0.01f));
            Assert.That(Tool("Tablet"), Is.True);
            Assert.That(Tool("Wrench"), Is.False);
            Show("cooling_failure", 400);
            Assert.That(ahmed.Phase, Is.EqualTo(EngineerPhase.Repairing));
            Assert.That(Tool("Wrench"), Is.True);
            var towards = (_floor.Machine("CNC-01").transform.position - service).normalized;
            Assert.That(Vector3.Dot(ahmed.transform.forward, towards), Is.GreaterThan(0.99f));
            yield return null;

            bool Tool(string name) => ahmed.GetComponentsInChildren<Transform>(true)
                .First(t => t.name == name).gameObject.activeSelf;
        }

        [UnityTest]
        public IEnumerator BuildingAgainLeavesNothingBehind()
        {
            Show("cooling_failure", 100);
            _floor.Build(Fixtures.Layout);
            yield return null;
            Assert.That(Object.FindObjectsByType<MachineView>(), Has.Length.EqualTo(10));
            Assert.That(Object.FindObjectsByType<WorkpieceView>(), Is.Empty);
            _floor.Demolish();
            yield return null;
            Assert.That(Object.FindObjectsByType<MachineView>(FindObjectsInactive.Include), Is.Empty);
        }
    }
}
