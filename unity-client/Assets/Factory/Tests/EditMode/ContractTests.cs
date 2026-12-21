using System.Collections.Generic;
using System.Linq;
using Factory.Contract;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using Newtonsoft.Json.Serialization;
using NUnit.Framework;

namespace Factory.Tests
{
    public class ContractTests
    {
        /// <summary>
        /// Reads an example strictly. Fails if the client lacks a field, or has one that the
        /// backend doesn't send, for example after a typing mistake.
        /// </summary>
        static T ReadStrictly<T>(string json)
        {
            var resolver = new RequireEverything { NamingStrategy = new SnakeCaseNamingStrategy() };
            return JsonConvert.DeserializeObject<T>(json, new JsonSerializerSettings
            {
                ContractResolver = resolver,
                Converters = ContractJson.Settings.Converters,
                DateParseHandling = DateParseHandling.None,
                MissingMemberHandling = MissingMemberHandling.Error,
            });
        }

        sealed class RequireEverything : DefaultContractResolver
        {
            protected override JsonProperty CreateProperty(
                System.Reflection.MemberInfo member, MemberSerialization serialization)
            {
                var property = base.CreateProperty(member, serialization);
                property.Required = Required.AllowNull; // the key must be there
                return property;
            }
        }

        [Test]
        public void EveryFieldOfTheExamplesIsKnown()
        {
            ReadStrictly<LiveMessage>(Fixtures.Example("state-message.snapshot"));
            ReadStrictly<LiveMessage>(Fixtures.Example("state-message.update"));
            ReadStrictly<RuntimeStatus>(Fixtures.Example("runtime-status"));
            ReadStrictly<Layout>(Fixtures.Example("layout"));
            ReadStrictly<List<ScenarioInfo>>(Fixtures.Example("scenarios"));
            ReadStrictly<ReadingHistory>(Fixtures.Example("reading-history"));
            ReadStrictly<GraphNeighbourhood>(Fixtures.Example("graph-neighborhood"));
            ReadStrictly<CommandAccepted>(Fixtures.Example("command-accepted"));
            ReadStrictly<CommandState>(Fixtures.Example("command-state"));
            ReadStrictly<List<WorkOrder>>(Fixtures.Example("work-orders"));
            ReadStrictly<AssistantInfo>(Fixtures.Example("assistant-info"));
            var answer = ReadStrictly<ChatAnswer>(Fixtures.Example("chat-answer"));
            Assert.That(answer.Mode, Is.EqualTo(AiMode.Demo));
            Assert.That(answer.Outcome, Is.EqualTo(ChatOutcome.Answered));
            Assert.That(answer.Evidence, Has.Count.GreaterThan(1));
            Assert.That(answer.Evidence, Has.None.Matches<Evidence>(
                e => e.Kind == EvidenceKind.Unknown || e.AsOfSequence != 361));
        }

        [Test]
        public void EveryValueOfTheRecordingsIsKnown()
        {
            foreach (var scenario in new[] { "cooling_failure", "conveyor_jam", "sensor_dropout" })
                foreach (var line in Fixtures.Recording(scenario).Where((_, i) => i % 5 == 0))
                {
                    var snapshot = ContractJson.ReadMessage(line).Snapshot;
                    Assert.That(snapshot.Machines, Has.None.Matches<Machine>(
                        m => m.Type == AssetType.Unknown
                             || m.OperatingState == OperatingState.Unknown));
                    Assert.That(snapshot.Sensors, Has.None.Matches<Sensor>(
                        s => s.Kind == SensorKind.Unknown || s.Quality == Quality.Unknown));
                    Assert.That(snapshot.Workpieces, Has.None.Matches<Workpiece>(
                        p => p.Stage == PartStage.Unknown));
                    Assert.That(snapshot.Engineers, Has.None.Matches<EngineerState>(
                        e => e.Phase == EngineerPhase.Unknown));
                    Assert.That(snapshot.Alerts, Has.None.Matches<Alert>(
                        a => a.Severity == Severity.Unknown || a.Basis == Basis.Unknown));
                }
        }

        [Test]
        public void ValuesAndUnitsArrive()
        {
            var message = ContractJson.ReadMessage(Fixtures.Example("state-message.snapshot"));
            var snapshot = message.Snapshot;
            var machine = snapshot.Machines.Single(m => m.AssetId == "CNC-01");
            var sensor = snapshot.Sensors.Single(s => s.SensorId == "CNC-01-TEMP");
            var engineer = snapshot.Engineers.Single(e => e.Name == "Ahmed");
            var part = snapshot.Workpieces.Single(p => p.PartId == "P-000041");

            Assert.That(message.Type, Is.EqualTo(MessageType.Snapshot));
            Assert.That(message.Status.State, Is.EqualTo(RuntimeState.Paused));
            Assert.That(snapshot.Sequence, Is.EqualTo(360));
            Assert.That(snapshot.SimulatedTimeS, Is.EqualTo(360));
            Assert.That(machine.Type, Is.EqualTo(AssetType.Cnc));
            Assert.That(machine.OperatingState, Is.EqualTo(OperatingState.Maintenance));
            Assert.That(machine.Health, Is.EqualTo(Health.Critical));
            Assert.That(machine.SpeedSetpointRatio, Is.EqualTo(0.7));
            Assert.That(sensor.Unit, Is.EqualTo("°C"));
            Assert.That(sensor.Value, Is.EqualTo(79.99).Within(0.01));
            Assert.That(sensor.Expected, Is.EqualTo(38.69).Within(0.01));
            Assert.That(engineer.Phase, Is.EqualTo(EngineerPhase.Repairing));
            Assert.That((engineer.X, engineer.Y), Is.EqualTo((1.0, 6.0)));
            Assert.That(part.Stage, Is.EqualTo(PartStage.Transfer));
            Assert.That(part.PositionM, Is.EqualTo(13.6));
        }

        [Test]
        public void TimestampsStayText()
        {
            var message = ContractJson.ReadMessage(Fixtures.Example("state-message.snapshot"));
            Assert.That(message.Snapshot.Run.StartedAtUtc, Does.EndWith("+00:00"));
        }

        [Test]
        public void AMinorVersionMayAddFieldsAndValues()
        {
            var root = JObject.Parse(Fixtures.Example("state-message.snapshot"));
            root["schema_version"] = "1.7";
            root["new_field"] = 1;
            root["snapshot"]["machines"][0]["operating_state"] = "DANCING";
            var message = ContractJson.ReadMessage(root.ToString());
            Assert.That(message.Snapshot.Machines[0].OperatingState,
                Is.EqualTo(OperatingState.Unknown));
        }

        [Test]
        public void AnotherMajorVersionIsRefused()
        {
            var error = Assert.Throws<ContractException>(
                () => ContractJson.ReadMessage("{\"schema_version\":\"2.0\",\"what\":[]}"));
            Assert.That(error.Incompatible, Is.True);

            var layout = JObject.Parse(Fixtures.Example("layout"));
            layout["schema_version"] = "2.0";
            error = Assert.Throws<ContractException>(
                () => ContractJson.ReadLayout(layout.ToString()));
            Assert.That(error.Incompatible, Is.True);
        }

        [TestCase("")]
        [TestCase("hello")]
        [TestCase("[]")]
        [TestCase("{}")]
        [TestCase("{\"schema_version\":1}")]
        [TestCase("{\"schema_version\":\"1.0\"}")]
        [TestCase("{\"schema_version\":\"1.0\",\"type\":\"status\"}")]
        [TestCase("{\"schema_version\":\"1.0\",\"type\":\"dance\",\"status\":{}}")]
        [TestCase("{\"schema_version\":\"1.0\",\"type\":\"update\",\"status\":{}}")]
        [TestCase("{\"schema_version\":\"1.0\",\"type\":\"update\",\"status\":{},\"events\":[]," +
                  "\"snapshot\":{}}")]
        [TestCase("{\"schema_version\":\"1.0\",\"type\":\"update\",\"status\":7}")]
        public void GarbageIsRefused(string json)
        {
            var error = Assert.Throws<ContractException>(() => ContractJson.ReadMessage(json));
            Assert.That(error.Incompatible, Is.False);
        }

        [Test]
        public void EveryMissingListIsNoticed()
        {
            foreach (var name in new[]
                     {
                         "run", "machines", "sensors", "alerts", "work_orders", "engineers",
                         "workpieces", "buffers", "production",
                     })
            {
                var root = JObject.Parse(Fixtures.Example("state-message.snapshot"));
                ((JObject)root["snapshot"]).Remove(name);
                Assert.Throws<ContractException>(
                    () => ContractJson.ReadMessage(root.ToString()), name);
            }
        }

        [Test]
        public void RequestsLookLikeTheExamples()
        {
            AssertSame("command-request", new CommandRequest
            {
                Action = "SetSpeed", AssetId = "CNC-02", SpeedRatio = 0.8,
            });
            AssertSame("fault-request", new FaultRequest
            {
                FailureMode = "SENSOR_DROPOUT", AssetId = "CNC-04", SensorId = "CNC-04-TEMP",
            });
            AssertSame("start-run-request", new StartRunRequest { ScenarioId = "cooling_failure" });
            AssertSame("pace-request", new PaceRequest { Pace = 5 });
            AssertSame("chat-request", new ChatRequest
            {
                Question = "Why was CNC-01 stopped?", SelectedAssetId = "CNC-01",
            });
        }

        static void AssertSame(string example, object request)
        {
            var wanted = JObject.Parse(Fixtures.Example(example));
            var written = JObject.Parse(ContractJson.Write(request));
            Assert.That(written.Properties().Select(p => p.Name),
                Is.EquivalentTo(wanted.Properties().Select(p => p.Name)));
            foreach (var property in wanted.Properties())
                Assert.That(written[property.Name].ToString(), Is.EqualTo(property.Value.ToString()));
        }
    }
}
