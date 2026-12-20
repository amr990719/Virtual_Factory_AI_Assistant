using System;
using System.Collections.Generic;
using System.Linq;
using Factory.App;
using Factory.Client;
using Factory.Contract;
using NUnit.Framework;
using UnityEngine;

namespace Factory.Tests
{
    /// <summary>Units and IDs on the way from the contract to the floor.</summary>
    public class FloorSpaceTests
    {
        [Test]
        public void EastIsXAndNorthIsZ()
        {
            Assert.That(FloorSpace.World(3, 4, 1.5f), Is.EqualTo(new Vector3(3, 1.5f, 4)));
        }

        [Test]
        public void AHeadingTurnsClockwiseFromNorth()
        {
            var east = FloorSpace.Heading(90) * Vector3.forward;
            Assert.That(Vector3.Distance(east, Vector3.right), Is.LessThan(1e-5f));
        }
    }

    public class CncMotionTests
    {
        static CyclePoint At(string phase, double progress) =>
            new("C1", "P1", phase, progress, 0.5);

        [Test]
        public void TheToolOnlyTouchesThePartWhileItCuts()
        {
            foreach (var phase in new[] { "LOAD", "ROUGH", "FINISH", "UNLOAD", null })
                for (var p = 0.0; p <= 1; p += 0.05)
                {
                    CncMotion.Tool(At(phase, p), out var cutting);
                    if (cutting)
                        Assert.That(phase, Is.EqualTo("ROUGH").Or.EqualTo("FINISH"));
                }
            CncMotion.Tool(At("ROUGH", 0.5), out var rough);
            Assert.That(rough, Is.True);
        }

        [Test]
        public void PhasesJoinUpWithoutAJump()
        {
            var parked = CncMotion.Tool(At("LOAD", 1), out _);
            foreach (var phase in new[] { "ROUGH", "FINISH" })
                foreach (var end in new[] { 0.0, 1.0 })
                    Assert.That(Vector3.Distance(parked, CncMotion.Tool(At(phase, end), out _)),
                        Is.LessThan(1e-3f), $"{phase} at {end}");
        }

        [Test]
        public void TheToolMovesSmoothly()
        {
            foreach (var phase in new[] { "ROUGH", "FINISH" })
            {
                var before = CncMotion.Tool(At(phase, 0), out _);
                for (var p = 0.001; p <= 1; p += 0.001)
                {
                    var now = CncMotion.Tool(At(phase, p), out _);
                    Assert.That(Vector3.Distance(before, now), Is.LessThan(0.03f), $"{phase} {p}");
                    before = now;
                }
            }
        }

        [Test]
        public void TheDoorIsShutWhileItCutsAndOpenForThePart()
        {
            Assert.That(CncMotion.DoorOpening(At("ROUGH", 0.5)), Is.EqualTo(0).Within(1e-5));
            Assert.That(CncMotion.DoorOpening(At("FINISH", 0.5)), Is.EqualTo(0).Within(1e-5));
            Assert.That(CncMotion.DoorOpening(At("UNLOAD", 0.5)), Is.EqualTo(1).Within(1e-5));
        }

        [Test]
        public void ThePartComesFromTheRackAndLeavesOnTheChute()
        {
            var rack = new Vector3(-3, 0.5f, 4);
            var fixture = new Vector3(1, 1.02f, 4);
            var chute = new Vector3(1, 0.85f, 1.45f);
            Assert.That(CncMotion.LoadPath(0, rack, fixture), Is.EqualTo(rack));
            Assert.That(CncMotion.LoadPath(1, rack, fixture), Is.EqualTo(fixture));
            Assert.That(CncMotion.LoadPath(0.45f, rack, fixture).y,
                Is.EqualTo(FloorSpace.GantryHeight).Within(1e-4));
            Assert.That(CncMotion.UnloadPath(0, fixture, chute), Is.EqualTo(fixture));
            Assert.That(CncMotion.UnloadPath(1, fixture, chute), Is.EqualTo(chute));
        }
    }

    public class RobotMotionTests
    {
        static readonly string[] Phases =
            { "APPROACH", "PICK", "TRANSFER", "ASSEMBLE", "PLACE", "RETURN" };

        static readonly Vector3 Lane = new(-2.1f, FloorSpace.WorkHeight, -1.6f);

        static CyclePoint At(string phase, double progress) =>
            new("C1", "P1", phase, progress, 0.5);

        [Test]
        public void PhasesJoinUpWithoutAJump()
        {
            for (var i = 0; i < Phases.Length; i++)
            {
                var end = RobotMotion.Gripper(At(Phases[i], 1));
                var start = RobotMotion.Gripper(At(Phases[(i + 1) % Phases.Length], 0));
                Assert.That(Vector3.Distance(end.Position, start.Position), Is.LessThan(0.01f),
                    $"after {Phases[i]}");
            }
        }

        [Test]
        public void ThePartNeverJumpsAndNeverLeavesTheGripperWhileCarried()
        {
            Vector3? before = null;
            foreach (var phase in Phases)
                for (var p = 0.0; p <= 1; p += 0.01)
                {
                    var point = At(phase, p);
                    var part = RobotMotion.Part(point, Lane);
                    var gripper = RobotMotion.Gripper(point);
                    if (gripper.Carrying)
                        Assert.That(Vector3.Distance(part, gripper.Position), Is.LessThan(1e-5f));
                    if (before != null)
                        Assert.That(Vector3.Distance(part, before.Value), Is.LessThan(0.16f),
                            $"{phase} {p:0.00}");
                    before = part;
                }
            Assert.That(Vector3.Distance(before!.Value, RobotMotion.PlacePoint), Is.LessThan(1e-5f));
        }

        [Test]
        public void ItPicksUpAfterClosingAndLetsGoAtThePlace()
        {
            Assert.That(RobotMotion.Gripper(At("APPROACH", 0.9)).Carrying, Is.False);
            Assert.That(RobotMotion.Gripper(At("TRANSFER", 0.5)).Carrying, Is.True);
            Assert.That(RobotMotion.Gripper(At("TRANSFER", 0.5)).Grip, Is.EqualTo(1));
            Assert.That(RobotMotion.Gripper(At("RETURN", 0.5)).Carrying, Is.False);
        }

        /// <summary>The joint angles, followed forwards, must end where the gripper should be.</summary>
        [Test]
        public void TheArmReachesEveryPose()
        {
            var shoulder = new Vector3(0, 0.9f, 0);
            foreach (var phase in Phases)
                for (var p = 0.0; p <= 1; p += 0.02)
                {
                    var wrist = RobotMotion.Gripper(At(phase, p)).Position
                                + Vector3.up * RobotView.WristToPart;
                    var arm = ArmAngles.Reach(
                        wrist - shoulder, RobotView.UpperArm, RobotView.Forearm);
                    var turn = Quaternion.Euler(0, arm.Yaw, 0) * Quaternion.Euler(arm.Shoulder, 0, 0);
                    var elbow = shoulder + turn * Vector3.up * RobotView.UpperArm;
                    turn *= Quaternion.Euler(arm.Elbow, 0, 0);
                    var end = elbow + turn * Vector3.up * RobotView.Forearm;
                    Assert.That(Vector3.Distance(end, wrist), Is.LessThan(0.005f), $"{phase} {p:0.00}");
                    var hand = turn * Quaternion.Euler(arm.Wrist, 0, 0) * Vector3.up;
                    Assert.That(Vector3.Distance(hand, Vector3.down), Is.LessThan(1e-3f));
                    Assert.That(elbow.y, Is.GreaterThan(0.9f), "the elbow stays up");
                }
        }
    }

    public class SlotTests
    {
        [Test]
        public void PartsThatWaitDontOverlap()
        {
            void Check(string name, int count, Func<int, Vector3> place)
            {
                for (var a = 0; a < count; a++)
                    for (var b = 0; b < a; b++)
                        Assert.That(Vector3.Distance(place(a), place(b)), Is.GreaterThan(0.36f),
                            $"{name} {a} and {b}");
            }
            var layout = Fixtures.Layout;
            int Capacity(string id) => layout.Buffers.First(x => x.BufferId == id).Capacity;
            Check("raw", Capacity("RAW-BUFFER"), i => Slots.Raw(Vector3.zero, i));
            Check("assembly", Capacity("ASSEMBLY-BUFFER"), i => Slots.Assembly(Vector3.zero, i));
            Check("CNC", Capacity("CNC-01-OUT"), i => Slots.CncOut(Vector3.zero, i));
        }
    }

    public class LampTests
    {
        [TestCase(OperatingState.Running, Health.Normal, Lamp.Green)]
        [TestCase(OperatingState.Starved, Health.Normal, Lamp.Amber)]
        [TestCase(OperatingState.Running, Health.Advisory, Lamp.Amber)]
        [TestCase(OperatingState.Running, Health.Unknown, Lamp.Amber)]
        [TestCase(OperatingState.Running, Health.Warning, Lamp.Amber)]
        [TestCase(OperatingState.Running, Health.Critical, Lamp.Red)]
        [TestCase(OperatingState.Stopped, Health.Critical, Lamp.Red)]
        [TestCase(OperatingState.Stopped, Health.Advisory, Lamp.Red)]
        [TestCase(OperatingState.Stopped, Health.Unknown, Lamp.Red)]
        [TestCase(OperatingState.Stopped, Health.Normal, Lamp.Red)]
        [TestCase(OperatingState.Maintenance, Health.Critical, Lamp.Blue)]
        public void TheLampFollowsStateAndHealth(OperatingState state, Health health, Lamp lamp)
        {
            Assert.That(StackLight.LampFor(state, health), Is.EqualTo(lamp));
        }
    }

    public class TextTests
    {
        [Test]
        public void TheAdvisoryBadgeSaysWhatTheTwinSuspects()
        {
            var frame = new Frame(Fixtures.Step("cooling_failure", 100).Snapshot);
            Assert.That(Texts.HealthOf(frame.Machine("CNC-01"), frame.Snapshot),
                Is.EqualTo("Twin: cooling suspected"));
            Assert.That(Texts.HealthOf(frame.Machine("CNC-02"), frame.Snapshot), Is.EqualTo("Normal"));
        }

        [Test]
        public void ReadingsHaveAUnitOrSayWhatIsWrong()
        {
            Sensor Make(double? value, Quality quality) => new()
            {
                Kind = SensorKind.Temperature, Unit = "°C", Value = value, Quality = quality,
            };
            Assert.That(Texts.Reading(Make(86.24, Quality.Good)), Is.EqualTo("86.2 °C"));
            Assert.That(Texts.Reading(Make(86.24, Quality.Stale)), Is.EqualTo("86.2 °C (stale)"));
            Assert.That(Texts.Reading(Make(86.24, Quality.Missing)), Is.EqualTo("no signal"));
            Assert.That(Texts.Reading(Make(null, Quality.Good)), Is.EqualTo("no signal"));
            Assert.That(Texts.Reading(null), Is.EqualTo("no signal"));
        }

        [TestCase(0, "00:00:00")]
        [TestCase(98.9, "00:01:38")]
        [TestCase(7200, "02:00:00")]
        public void TheClockShowsSimulatedTime(double seconds, string text)
        {
            Assert.That(Texts.Clock(seconds), Is.EqualTo(text));
        }

        [Test]
        public void TimesOfTheLoopKeepTheirHours()
        {
            Assert.That(Texts.ShortClock(310), Is.EqualTo("05:10"));
            Assert.That(Texts.ShortClock(3910), Is.EqualTo("01:05:10"));
        }

        [Test]
        public void NumbersLookTheSameOnEveryComputer()
        {
            // Unity's test runner ignores [SetCulture].
            var thread = System.Threading.Thread.CurrentThread;
            var before = thread.CurrentCulture;
            thread.CurrentCulture = new System.Globalization.CultureInfo("de-DE");
            try
            {
                Assert.That(4.5.ToString("0.#"), Is.EqualTo("4,5"), "the culture is German");
                Assert.That(Texts.Limit(4.5), Is.EqualTo("4.5"));
                Assert.That(Texts.Limit(95), Is.EqualTo("95"));
                Assert.That(Texts.Number(4.56, 1), Is.EqualTo("4.6"));
                Assert.That(Texts.Clock(4000.5), Is.EqualTo("01:06:40"));
            }
            finally
            {
                thread.CurrentCulture = before;
            }
        }

        [Test]
        public void EveryRestartCheckOfTheContractHasAName()
        {
            var codes = new HashSet<string>();
            for (var i = 310; i <= 464; i++)
                codes.UnionWith(Fixtures.Step("cooling_failure", i).Snapshot.Machines[0]
                    .FailedRestartChecks ?? Array.Empty<string>());
            Assert.That(codes, Is.EquivalentTo(new[]
            {
                "repair_complete", "cooled_down", "no_active_warning", "engineer_clear",
                "not_locked_out",
            }));
            Assert.That(Texts.RestartCheck("not_locked_out"), Is.EqualTo("Maintenance lock removed"));
            Assert.That(Texts.RestartCheck("engineer_clear"), Is.EqualTo("Engineer clear of the machine"));
        }
    }

    public class SensorHistoryTests
    {
        const string Scenario = "cooling_failure";
        const string Id = "CNC-01-TEMP";

        static Frame FrameAt(int sequence) => new(Fixtures.Step(Scenario, sequence).Snapshot);

        static ReadingHistory Stored(params (double Time, double? Mean)[] points) => new()
        {
            SensorId = Id,
            Points = points.Select(p => new HistoryPoint { ToS = p.Time, Mean = p.Mean }).ToList(),
        };

        [Test]
        public void StoredReadingsComeBeforeTheLiveOnes()
        {
            var history = new SensorHistory(Id);
            history.Add(FrameAt(10));
            history.Add(FrameAt(11));
            history.Load(Stored((8, 60), (9, 61), (10, 62)));
            history.Add(FrameAt(12));
            Assert.That(history.Points.Select(p => p.Time), Is.EqualTo(new[] { 8.0, 9, 10, 11, 12 }));
            Assert.That(history.Points[2].Value, Is.EqualTo(62));
        }

        [Test]
        public void ARepeatedStepIsAddedOnce()
        {
            var history = new SensorHistory(Id);
            history.Add(FrameAt(10));
            history.Add(FrameAt(10));
            history.Add(FrameAt(9));
            Assert.That(history.Points, Has.Count.EqualTo(1));
        }

        [Test]
        public void AMissingReadingIsAGap()
        {
            var history = new SensorHistory("CNC-02-TEMP");
            for (var i = 1; i <= 120; i++)
                history.Add(new Frame(Fixtures.Step("sensor_dropout", i).Snapshot));
            Assert.That(history.Points[0].Value, Is.Not.Null);
            Assert.That(history.Points[^1].Value, Is.Null);
        }

        [Test]
        public void OnlyTheLastTenMinutesAreKept()
        {
            var history = new SensorHistory(Id);
            history.Load(Stored((1, 60), (500, 61), (1000, 62)));
            Assert.That(history.Points.Select(p => p.Time), Is.EqualTo(new[] { 500.0, 1000 }));
        }

        [Test]
        public void TheChartsScaleHasEveryPointAndLimit()
        {
            var sensor = Fixtures.Layout.Sensors.First(s => s.SensorId == Id);
            var points = new[] { new ReadingPoint(1, 63.2, 20.1), new ReadingPoint(2, 101.7, null) };
            var (low, high, step) = SensorChart.ScaleFor(points, sensor);
            Assert.That(low, Is.LessThanOrEqualTo(20.1));
            Assert.That(high, Is.GreaterThan(101.7));
            Assert.That(high / step, Is.EqualTo(Math.Round(high / step)).Within(1e-9));
            Assert.That((high - low) / step, Is.InRange(3, 8));
        }
    }

    public class RadialLayoutTests
    {
        static GraphNeighbourhood Graph => ContractJson.Read<GraphNeighbourhood>(
            Fixtures.Example("graph-neighborhood"));

        [Test]
        public void EveryNodeHasItsOwnPlaceInsideTheCircle()
        {
            var graph = Graph;
            var places = RadialLayout.Place(graph.Nodes, graph.Edges, "Machine:CNC-01");
            Assert.That(places.Keys, Is.EquivalentTo(graph.Nodes.Select(n => n.NodeId)));
            Assert.That(places["Machine:CNC-01"], Is.EqualTo((0.0, 0.0)));
            var all = places.Values.ToList();
            for (var a = 0; a < all.Count; a++)
            {
                Assert.That(Math.Sqrt(all[a].X * all[a].X + all[a].Y * all[a].Y),
                    Is.LessThanOrEqualTo(1 + 1e-9));
                for (var b = 0; b < a; b++)
                    Assert.That(Math.Pow(all[a].X - all[b].X, 2) + Math.Pow(all[a].Y - all[b].Y, 2),
                        Is.GreaterThan(0.01), $"{a} and {b}");
            }
        }

        [Test]
        public void TheSameGraphGivesTheSamePicture()
        {
            var graph = Graph;
            var shuffled = graph.Nodes.Reverse().ToList();
            Assert.That(RadialLayout.Place(shuffled, graph.Edges, "Machine:CNC-01"),
                Is.EquivalentTo(RadialLayout.Place(graph.Nodes, graph.Edges, "Machine:CNC-01")));
        }

        [Test]
        public void ALonelyNodeIsFine()
        {
            var nodes = new[] { new GraphNode { NodeId = "Machine:X", Label = "Machine" } };
            Assert.That(RadialLayout.Place(nodes, Array.Empty<GraphEdge>(), "Machine:X"),
                Has.Count.EqualTo(1));
        }
    }

    public class SessionTests
    {
        [TestCase("http://127.0.0.1:8000")]
        [TestCase("http://localhost:9000/")]
        [TestCase("https://factory.example")]
        public void GoodAddressesAreTaken(string address)
        {
            var session = new Session();
            Assert.That(session.TrySetAddress(address, out var problem), Is.True, problem);
            Assert.That(session.Address.ToString().TrimEnd('/'), Is.EqualTo(address.TrimEnd('/')));
        }

        [TestCase("")]
        [TestCase("127.0.0.1:8000")]
        [TestCase("ftp://127.0.0.1")]
        [TestCase("http://factory.example", TestName = "The token would travel in clear text")]
        [TestCase("http://user:secret@127.0.0.1:8000")]
        public void BadAddressesAreRefused(string address)
        {
            var session = new Session();
            var before = session.Address;
            Assert.That(session.TrySetAddress(address, out var problem), Is.False);
            Assert.That(problem, Is.Not.Empty);
            Assert.That(session.Address, Is.EqualTo(before));
        }

        [TestCase("0", true)]
        [TestCase("9007199254740991", true)]
        [TestCase("9007199254740992", false)]
        [TestCase("-1", false)]
        [TestCase("1.5", false)]
        [TestCase("", false)]
        public void SeedsAreWholeNumbersThatJsonKeeps(string text, bool good)
        {
            Assert.That(ControlsPresenter.TryReadSeed(text, out _), Is.EqualTo(good));
        }
    }
}
