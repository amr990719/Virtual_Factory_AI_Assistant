using System;
using System.Collections.Generic;
using System.Linq;
using Factory.Client;
using Factory.Contract;
using NUnit.Framework;

namespace Factory.Tests
{
    public class SnapshotStoreTests
    {
        const string Scenario = "cooling_failure";

        static SnapshotStore StoreUpTo(int sequence)
        {
            var store = new SnapshotStore();
            for (var i = 1; i <= sequence; i++)
                store.Apply(Fixtures.Step(Scenario, i));
            return store;
        }

        [Test]
        public void StepsAreAddedInOrder()
        {
            var store = new SnapshotStore();
            Assert.That(store.Apply(Fixtures.Step(Scenario, 1)), Is.EqualTo(Applied.Replaced));
            Assert.That(store.Apply(Fixtures.Step(Scenario, 2)), Is.EqualTo(Applied.Added));
            Assert.That(store.Latest.Sequence, Is.EqualTo(2));
            Assert.That(store.FrameCount, Is.EqualTo(2));
        }

        [Test]
        public void OldAndRepeatedStepsAreIgnored()
        {
            var store = StoreUpTo(5);
            Assert.That(store.Apply(Fixtures.Step(Scenario, 5)), Is.EqualTo(Applied.Outdated));
            Assert.That(store.Apply(Fixtures.Step(Scenario, 3)), Is.EqualTo(Applied.Outdated));
            Assert.That(store.Latest.Sequence, Is.EqualTo(5));
        }

        [Test]
        public void AGapNeedsASnapshot()
        {
            var store = StoreUpTo(5);
            Assert.That(store.Apply(Fixtures.Step(Scenario, 7)), Is.EqualTo(Applied.Gap));
            Assert.That(store.Latest.Sequence, Is.EqualTo(5));
            Assert.That(store.Apply(Fixtures.SnapshotAt(Scenario, 8)), Is.EqualTo(Applied.Replaced));
            Assert.That(store.Apply(Fixtures.Step(Scenario, 9)), Is.EqualTo(Applied.Added));
        }

        [Test]
        public void AnUpdateAloneCantStartAnything()
        {
            Assert.That(new SnapshotStore().Apply(Fixtures.Step(Scenario, 2)),
                Is.EqualTo(Applied.Gap));
        }

        [Test]
        public void AnUpdateOfAnotherRunIsAGap()
        {
            var store = StoreUpTo(3);
            Assert.That(store.Apply(Fixtures.Step("conveyor_jam", 4)), Is.EqualTo(Applied.Gap));
            Assert.That(store.Latest.RunId, Is.EqualTo("recorded-cooling_failure"));
        }

        [Test]
        public void ANewRunReplacesEverything()
        {
            var store = StoreUpTo(150);
            Assert.That(store.Events, Is.Not.Empty);
            var runs = new List<string>();
            store.RunChanged += run => runs.Add(run.RunId);

            store.Apply(Fixtures.SnapshotAt(Scenario, 1, "another-run"));

            Assert.That(runs, Is.EqualTo(new[] { "another-run" }));
            Assert.That(store.Latest.Sequence, Is.EqualTo(1));
            Assert.That(store.FrameCount, Is.EqualTo(1));
            Assert.That(store.Events, Is.Empty);
        }

        [Test]
        public void AResyncKeepsTheRunAndDoesntRepeatEvents()
        {
            var store = StoreUpTo(150);
            var changed = false;
            store.RunChanged += _ => changed = true;
            var before = store.Events.Select(e => e.EventId).ToList();
            var version = store.EventsVersion;

            store.Apply(Fixtures.SnapshotAt(Scenario, 144)); // it has events that are known already

            Assert.That(changed, Is.False);
            Assert.That(store.Events.Select(e => e.EventId), Is.EqualTo(before));
            Assert.That(store.EventsVersion, Is.EqualTo(version));
        }

        [Test]
        public void StatusMessagesOnlyChangeTheStatus()
        {
            var store = StoreUpTo(3);
            Assert.That(store.Apply(Fixtures.Status(RuntimeState.Paused)),
                Is.EqualTo(Applied.StatusOnly));
            Assert.That(store.Status.Paused, Is.True);
            Assert.That(store.Latest.Sequence, Is.EqualTo(3));
        }

        [Test]
        public void MemoryIsBounded()
        {
            var store = StoreUpTo(600);
            Assert.That(store.FrameCount, Is.EqualTo(SnapshotStore.MaxFrames));
            var many = Enumerable.Range(0, SnapshotStore.MaxEvents + 50).Select(i =>
                new FactoryEvent { EventId = "X" + i, Sequence = 1000 + i }).ToList();
            store.AddEarlier(store.Latest.RunId, many);
            Assert.That(store.Events, Has.Count.EqualTo(SnapshotStore.MaxEvents));
            Assert.That(store.Events[^1], Is.SameAs(many[^1]), "the oldest are dropped");
        }

        [Test]
        public void EventsComeInOrder()
        {
            var events = StoreUpTo(600).Events;
            Assert.That(events.Select(e => (e.Sequence, e.Index)), Is.Ordered);
            Assert.That(events.Select(e => e.EventId), Is.Unique);
        }

        [Test]
        public void AMomentLiesBetweenItsSteps()
        {
            var store = StoreUpTo(10);
            var moment = store.At(4.25, 0.1, true);
            Assert.That(moment.From.Time, Is.EqualTo(4));
            Assert.That(moment.To.Time, Is.EqualTo(5));
            Assert.That(moment.Alpha, Is.EqualTo(0.25).Within(1e-9));
            Assert.That(store.FrameCount, Is.EqualTo(7), "earlier steps aren't needed any more");
        }

        [Test]
        public void ExactlyOnAStepItsStateCounts()
        {
            var moment = StoreUpTo(10).At(10, 0, true);
            Assert.That(moment.From.Time, Is.EqualTo(10));
            Assert.That(moment.To, Is.SameAs(moment.From));
            Assert.That(moment.Alpha, Is.Zero);
        }
    }

    public class PresentationClockTests
    {
        const double Frame = 1 / 60.0;

        sealed class Backend
        {
            public readonly PresentationClock Clock = new();
            readonly Random _random = new(1);
            double _wall;
            double _nextArrival;

            public double Latest = 100;
            public double Pace = 1;
            public bool Running = true;
            public bool Live = true;
            public double JitterS;
            public readonly List<double> Speeds = new();

            public Backend() => Clock.Reset(Latest);

            public void Run(double seconds, double frame = Frame)
            {
                for (var end = _wall + seconds; _wall < end;)
                {
                    _wall += frame;
                    while (Running && _wall >= _nextArrival + JitterS * _random.NextDouble())
                    {
                        Latest += 1;
                        _nextArrival = Math.Max(_nextArrival, _wall - 10) + 1 / Pace;
                    }
                    Clock.Advance(frame, Latest, Pace, Running, Live, 1);
                    Assert.That(Clock.Time, Is.LessThanOrEqualTo(Latest), "never ahead");
                    Assert.That(Clock.Delta, Is.GreaterThanOrEqualTo(0), "never backwards");
                    Speeds.Add(Clock.Delta / frame);
                }
            }
        }

        [TestCase(1)]
        [TestCase(5)]
        [TestCase(10)]
        public void ItFollowsAtTheBackendsPace(double pace)
        {
            var backend = new Backend { Pace = pace, JitterS = 0.02 };
            backend.Run(20);
            backend.Speeds.Clear();
            backend.Run(20);
            Assert.That(backend.Speeds.Average(), Is.EqualTo(pace).Within(0.02 * pace));
            Assert.That(backend.Speeds.Min(), Is.GreaterThan(0.85 * pace), "no stalls");
            Assert.That(backend.Speeds.Max(), Is.LessThan(1.15 * pace), "no jumps");
            Assert.That(backend.Latest - backend.Clock.Time, Is.LessThan(2.5), "close behind");
        }

        [Test]
        public void APauseEndsExactlyOnTheLastStep()
        {
            var backend = new Backend { Pace = 5 };
            backend.Run(3);
            backend.Running = false;
            backend.Run(2);
            Assert.That(backend.Clock.Time, Is.EqualTo(backend.Latest));
            Assert.That(backend.Clock.Delta, Is.Zero);
        }

        [Test]
        public void ASingleStepIsShown()
        {
            var backend = new Backend { Running = false };
            backend.Latest += 1;
            backend.Run(0.25);
            Assert.That(backend.Clock.Time, Is.EqualTo(100.5).Within(0.1), "it moves there");
            backend.Run(0.5);
            Assert.That(backend.Clock.Time, Is.EqualTo(101));
        }

        [Test]
        public void ALostConnectionFreezesAtOnce()
        {
            var backend = new Backend();
            backend.Run(3);
            var time = backend.Clock.Time;
            backend.Live = false;
            backend.Run(3);
            Assert.That(backend.Clock.Time, Is.EqualTo(time));
            Assert.That(backend.Clock.Delta, Is.Zero);
        }

        [Test]
        public void AChangeOfPaceIsFollowed()
        {
            var backend = new Backend();
            backend.Run(5);
            backend.Pace = 10;
            backend.Run(5);
            Assert.That(backend.Latest - backend.Clock.Time, Is.LessThan(2.5));
            backend.Pace = 1;
            backend.Run(5);
            backend.Speeds.Clear();
            backend.Run(10);
            Assert.That(backend.Speeds.Max(), Is.LessThan(1.3));
        }

        [Test]
        public void ALongHitchIsCaughtUp()
        {
            var backend = new Backend { Pace = 10 };
            backend.Run(3);
            backend.Run(4, frame: 4); // the main thread stood still for 4 s
            backend.Run(1);
            Assert.That(backend.Latest - backend.Clock.Time, Is.LessThan(3));
        }

        [Test]
        public void AResetStartsAtTheSnapshot()
        {
            var backend = new Backend();
            backend.Run(3);
            backend.Clock.Reset(7);
            Assert.That(backend.Clock.Time, Is.EqualTo(7));
            Assert.That(backend.Clock.Delta, Is.Zero);
        }
    }

    public class CycleTests
    {
        static readonly Layout Layout = Fixtures.Layout;

        static Cycle CycleOf(string asset) =>
            new(Layout.Machines.Single(m => m.AssetId == asset).Cycle, Layout.StepS);

        [Test]
        public void EveryCommittedStateIsHitExactly()
        {
            var cycle = CycleOf("ROBOT-01");
            for (var i = 1; i < 120; i++)
            {
                var machine = new Frame(Fixtures.Step("cooling_failure", i).Snapshot)
                    .Machine("ROBOT-01");
                var point = cycle.Of(machine);
                Assert.That(point.CycleId, Is.EqualTo(machine.CycleId));
                if (!point.Active || machine.Phase == null)
                    continue;
                Assert.That(point.Phase, Is.EqualTo(machine.Phase));
                Assert.That(point.Progress, Is.EqualTo(machine.PhaseProgress).Within(1e-9));
            }
        }

        [TestCase("cooling_failure", "CNC-03")]
        [TestCase("cooling_failure", "ROBOT-02")]
        [TestCase("conveyor_jam", "CNC-02")] // it has to wait with a finished part
        [TestCase("conveyor_jam", "ROBOT-01")]
        public void MotionIsContinuousAndNeverGoesBack(string scenario, string asset)
        {
            var cycle = CycleOf(asset);
            Machine previous = null;
            string id = null;
            var share = 0.0;
            for (var i = 1; i < 300; i++)
            {
                var next = new Frame(Fixtures.Step(scenario, i).Snapshot).Machine(asset);
                for (var alpha = 0.0; previous != null && alpha <= 1.0001; alpha += 0.1)
                {
                    var point = cycle.Between(previous, next, alpha);
                    if (!point.Active)
                        continue;
                    if (point.CycleId == id)
                        Assert.That(point.Share, Is.InRange(share - 1e-9, share + 0.02));
                    else if (id != null) // the recording starts within a cycle
                        Assert.That(point.Share, Is.LessThan(0.02), "a cycle starts at its start");
                    (id, share) = (point.CycleId, point.Share);
                }
                previous = next;
            }
        }

        [Test]
        public void AFinishedPartWaitsAtTheEndOfTheCycle()
        {
            var machine = new Frame(Fixtures.Step("conveyor_jam", 210).Snapshot).Machine("CNC-02");
            Assert.That(machine.OperatingState, Is.EqualTo(OperatingState.Blocked));
            var point = CycleOf("CNC-02").Of(machine);
            Assert.That(point.Phase, Is.EqualTo("UNLOAD"));
            Assert.That(point.Progress, Is.EqualTo(1));
        }

        [Test]
        public void ACycleThatWasGivenUpIsNotPlayedToItsEnd()
        {
            var cycle = CycleOf("CNC-02");
            var busy = new Machine { CycleId = "C1", PartId = "P1", Phase = "ROUGH", PhaseProgress = 0.2 };
            foreach (var next in new[] { new Machine(), new Machine { CycleId = "C2", Phase = "LOAD" } })
            {
                var point = cycle.Between(busy, next, 0.9);
                Assert.That(point.CycleId, Is.EqualTo("C1"));
                Assert.That(point.Progress, Is.EqualTo(0.2).Within(1e-9));
            }
        }

        [Test]
        public void AStoppedMachineStandsStill()
        {
            var cycle = CycleOf("CNC-01");
            var a = new Frame(Fixtures.Step("cooling_failure", 330).Snapshot).Machine("CNC-01");
            var b = new Frame(Fixtures.Step("cooling_failure", 331).Snapshot).Machine("CNC-01");
            Assert.That(cycle.Between(a, b, 0.9).Share, Is.EqualTo(cycle.Of(a).Share));
        }

        [Test]
        public void ThePartBelongsToTheCycle()
        {
            var cycle = CycleOf("CNC-05");
            // CNC-05 finishes P-000010 and starts another part within a step.
            for (var i = 78; i < 84; i++)
            {
                var a = new Frame(Fixtures.Step("cooling_failure", i).Snapshot).Machine("CNC-05");
                var b = new Frame(Fixtures.Step("cooling_failure", i + 1).Snapshot)
                    .Machine("CNC-05");
                foreach (var alpha in new[] { 0.01, 0.5, 0.99 })
                {
                    var point = cycle.Between(a, b, alpha);
                    var source = point.CycleId == a.CycleId ? a : b;
                    Assert.That(point.PartId, Is.EqualTo(source.PartId));
                }
            }
        }
    }

    public class LoopStoryTests
    {
        static IReadOnlyList<FactoryEvent> EventsOf(string scenario)
        {
            var store = new SnapshotStore();
            for (var i = 1; i <= Fixtures.Recording(scenario).Count; i++)
                store.Apply(Fixtures.Step(scenario, i));
            return store.Events;
        }

        [Test]
        public void TheCoolingFailureTellsTheWholeStory()
        {
            var story = LoopStory.Latest(EventsOf("cooling_failure"), 600);
            var times = Enum.GetValues(typeof(LoopStep)).Cast<LoopStep>()
                .ToDictionary(s => s, s => story[s]);
            Assert.That(times.Values, Has.None.Null);
            Assert.That(story.AssetId, Is.EqualTo("CNC-01"));
            Assert.That(story.Closed, Is.True);
            Assert.That(times[LoopStep.Advisory], Is.EqualTo(98));
            Assert.That(times[LoopStep.Warning], Is.EqualTo(144));
            Assert.That(times[LoopStep.Derate], Is.EqualTo(144));
            Assert.That(times[LoopStep.Trip], Is.EqualTo(310));
            Assert.That(times[LoopStep.WorkOrder], Is.EqualTo(310));
            Assert.That(times[LoopStep.Inspection], Is.EqualTo(320));
            Assert.That(times[LoopStep.Repair], Is.EqualTo(355));
            Assert.That(times[LoopStep.Cooldown], Is.EqualTo(393));
            Assert.That(times[LoopStep.InterlockCheck], Is.EqualTo(464));
            Assert.That(times[LoopStep.Restart], Is.EqualTo(464));
        }

        [Test]
        public void NothingIsToldBeforeItHappens()
        {
            var events = EventsOf("cooling_failure");
            Assert.That(LoopStory.Latest(events, 97), Is.Null);
            var story = LoopStory.Latest(events, 200);
            Assert.That(story[LoopStep.Derate], Is.EqualTo(144));
            Assert.That(story[LoopStep.Trip], Is.Null);
            Assert.That(story.Closed, Is.False);
        }

        [Test]
        public void TwoEpisodesAtOnceKeepTheirOwnStories()
        {
            FactoryEvent Make(string type, string episode, string asset, double at) => new()
            {
                EventType = type, CorrelationId = episode, AssetId = asset, SimulatedTimeS = at,
            };
            var events = new[]
            {
                Make("EpisodeOpened", "EP-1", "CNC-01", 1), Make("EpisodeOpened", "EP-2", "CONV-01", 2),
                Make("WorkOrderChanged", "EP-1", "CNC-01", 3), Make("WorkOrderChanged", "EP-2", "CONV-01", 4),
            };
            Assert.That(LoopStory.Latest(events, 9).AssetId, Is.EqualTo("CONV-01"));
            Assert.That(LoopStory.Latest(events, 9)[LoopStep.WorkOrder], Is.EqualTo(4));
            Assert.That(LoopStory.Latest(events, 9, "CNC-01")[LoopStep.WorkOrder], Is.EqualTo(3));
            Assert.That(LoopStory.Latest(events, 9, "CNC-02").AssetId, Is.EqualTo("CONV-01"));
        }

        [Test]
        public void AJamHasNoDeratingAndNoCooldown()
        {
            var story = LoopStory.Latest(EventsOf("conveyor_jam"), 400);
            Assert.That(story.AssetId, Is.EqualTo("CONV-01"));
            Assert.That(story[LoopStep.Trip], Is.EqualTo(130));
            Assert.That(story[LoopStep.Restart], Is.EqualTo(220));
            Assert.That(story[LoopStep.Warning], Is.Null);
            Assert.That(story[LoopStep.Derate], Is.Null);
            Assert.That(story[LoopStep.Cooldown], Is.Null);
        }
    }
}
