using System.Collections.Generic;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace Factory.Contract
{
    // The JSON contract of the backend, see docs/contract/README.md. Property names become
    // snake_case. Nothing here can be changed after it was read, so messages may cross threads.

    public sealed class RunInfo
    {
        public string RunId { get; init; }
        public string ScenarioId { get; init; }
        public string ScenarioTitle { get; init; }
        public long Seed { get; init; }
        public string ConfigVersion { get; init; }
        public string StartedAtUtc { get; init; }
    }

    public sealed class Machine
    {
        public string AssetId { get; init; }
        public AssetType Type { get; init; }
        public OperatingState OperatingState { get; init; }
        public Health Health { get; init; }
        public string EpisodeId { get; init; }
        public IReadOnlyList<string> AlertIds { get; init; }
        public bool Derated { get; init; }
        public bool StoppedByTwin { get; init; }
        /// <summary>Null unless the twin has stopped the machine.</summary>
        public IReadOnlyList<string> FailedRestartChecks { get; init; }
        public double SpeedSetpointRatio { get; init; }
        public double? SpeedActualRatio { get; init; }
        public double Load { get; init; }
        public double PowerW { get; init; }
        public double? CoolantBoost { get; init; }
        public string CycleId { get; init; }
        public string Phase { get; init; }
        public double? PhaseStartedAtS { get; init; }
        public double? PhaseProgress { get; init; }
        public string PartId { get; init; }
        public int PartsCompleted { get; init; }
        public double DowntimeS { get; init; }
        public double EnergyKwh { get; init; }
    }

    public sealed class Sensor
    {
        public string SensorId { get; init; }
        public string AssetId { get; init; }
        public SensorKind Kind { get; init; }
        public string Unit { get; init; }
        public double? Value { get; init; }
        public Quality Quality { get; init; }
        public double? SampledAtS { get; init; }
        public double? Expected { get; init; }
    }

    public sealed class Alert
    {
        public string AlertId { get; init; }
        public string EpisodeId { get; init; }
        public string AssetId { get; init; }
        public string RuleId { get; init; }
        public string Kind { get; init; }
        public Severity Severity { get; init; }
        public Basis Basis { get; init; }
        public string Message { get; init; }
        public double RaisedAtS { get; init; }
        public IReadOnlyList<string> SensorIds { get; init; }
        public double Value { get; init; }
        public double Threshold { get; init; }
        public string Unit { get; init; }
        public double? Expected { get; init; }
        public string SuspectedCause { get; init; }
    }

    public sealed class WorkOrder
    {
        public string WorkOrderId { get; init; }
        public string EpisodeId { get; init; }
        public string AssetId { get; init; }
        public string Priority { get; init; }
        public string Status { get; init; }
        public string RequiredSkill { get; init; }
        public string Reason { get; init; }
        public string SuspectedCause { get; init; }
        public IReadOnlyList<string> ConfirmedCauses { get; init; }
        public IReadOnlyList<string> RepairedCauses { get; init; }
        public string EngineerId { get; init; }
        public double CreatedAtS { get; init; }
        public double UpdatedAtS { get; init; }
    }

    public sealed class EngineerState
    {
        public string EngineerId { get; init; }
        public string Name { get; init; }
        public EngineerPhase Phase { get; init; }
        [JsonProperty("x_m")] public double X { get; init; }
        [JsonProperty("y_m")] public double Y { get; init; }
        public string WorkOrderId { get; init; }
        public string AssetId { get; init; }
        public double PhaseStartedAtS { get; init; }
        public double? PhaseEndsAtS { get; init; }
    }

    public sealed class Workpiece
    {
        public string PartId { get; init; }
        public PartStage Stage { get; init; }
        public string OwnerId { get; init; }
        public int? Slot { get; init; }
        public double? PositionM { get; init; }
        public double? Progress { get; init; }
    }

    public sealed class BufferState
    {
        public string BufferId { get; init; }
        public int Count { get; init; }
        public int Capacity { get; init; }
    }

    public sealed class Production
    {
        public int PartsCreated { get; init; }
        public int PartsFinished { get; init; }
        public int PartsScrapped { get; init; }
        public int WorkInProgress { get; init; }
        public double ThroughputPerHour { get; init; }
        public double EnergyKwh { get; init; }
    }

    /// <summary>Everything about the factory after one committed step.</summary>
    public sealed class Snapshot
    {
        public RunInfo Run { get; init; }
        public long Sequence { get; init; }
        public double SimulatedTimeS { get; init; }
        public string RecordedAtUtc { get; init; }
        public IReadOnlyList<Machine> Machines { get; init; }
        public IReadOnlyList<Sensor> Sensors { get; init; }
        public IReadOnlyList<Alert> Alerts { get; init; }
        public IReadOnlyList<WorkOrder> WorkOrders { get; init; }
        public IReadOnlyList<EngineerState> Engineers { get; init; }
        public IReadOnlyList<Workpiece> Workpieces { get; init; }
        public IReadOnlyList<BufferState> Buffers { get; init; }
        public Production Production { get; init; }
    }

    public sealed class FactoryEvent
    {
        public string EventId { get; init; }
        public string RunId { get; init; }
        public long Sequence { get; init; }
        public int Index { get; init; }
        public double SimulatedTimeS { get; init; }
        public string RecordedAtUtc { get; init; }
        public string AssetId { get; init; }
        public string EventType { get; init; }
        public string CorrelationId { get; init; }
        public string Summary { get; init; }
        public JObject Payload { get; init; }
    }

    public sealed class ProjectionStatus
    {
        public bool Available { get; init; }
        public string RunId { get; init; }
        public long? ProjectedSequence { get; init; }
        public long? LagSteps { get; init; }
        public double LagWallS { get; init; }
        public int PendingChanges { get; init; }
        public string UpdatedAtUtc { get; init; }
        public string Error { get; init; }
    }

    public sealed class RuntimeStatus
    {
        public RuntimeState State { get; init; }
        public bool Paused { get; init; }
        public double Pace { get; init; }
        public string Problem { get; init; }
        public double DroppedWallS { get; init; }
        public ProjectionStatus Projection { get; init; }
        public AiMode AiMode { get; init; }
    }

    /// <summary>A live message. `Snapshot` and `Events` are null in a status message.</summary>
    public sealed class LiveMessage
    {
        public string SchemaVersion { get; init; }
        public MessageType Type { get; init; }
        public RuntimeStatus Status { get; init; }
        public Snapshot Snapshot { get; init; }
        public IReadOnlyList<FactoryEvent> Events { get; init; }
    }

    // --- Static data --------------------------------------------------------------------------

    public sealed class Position
    {
        [JsonProperty("x_m")] public double X { get; init; }
        [JsonProperty("y_m")] public double Y { get; init; }
    }

    public sealed class AreaLayout
    {
        public string AreaId { get; init; }
        public string Name { get; init; }
        public Position Centre { get; init; }
        public double WidthM { get; init; }
        public double DepthM { get; init; }
    }

    public sealed class CyclePhase
    {
        public string Name { get; init; }
        public double DurationS { get; init; }
    }

    public sealed class MachineLayout
    {
        public string AssetId { get; init; }
        public AssetType Type { get; init; }
        public string AreaId { get; init; }
        public Position Position { get; init; }
        public double HeadingDeg { get; init; }
        public Position ServicePoint { get; init; }
        public IReadOnlyList<string> Components { get; init; }
        public IReadOnlyList<CyclePhase> Cycle { get; init; }
    }

    public sealed class Infeed
    {
        public string FromAssetId { get; init; }
        public double AtM { get; init; }
    }

    public sealed class ConveyorLayout
    {
        public string AssetId { get; init; }
        public Position Start { get; init; }
        public Position End { get; init; }
        public double LengthM { get; init; }
        [JsonProperty("nominal_speed_m_s")] public double NominalSpeed { get; init; }
        public IReadOnlyList<Infeed> Infeeds { get; init; }
        public string DischargeTo { get; init; }
    }

    public sealed class BufferLayout
    {
        public string BufferId { get; init; }
        public int Capacity { get; init; }
        public string AnchorId { get; init; }
        public Position Position { get; init; }
    }

    public sealed class SensorLayout
    {
        public string SensorId { get; init; }
        public string AssetId { get; init; }
        public SensorKind Kind { get; init; }
        public string Unit { get; init; }
        public double? WarningLimit { get; init; }
        public double? CriticalLimit { get; init; }
    }

    public sealed class EngineerLayout
    {
        public string EngineerId { get; init; }
        public string Name { get; init; }
        public IReadOnlyList<string> Skills { get; init; }
        public IReadOnlyList<string> ResponsibleFor { get; init; }
        public Position Home { get; init; }
    }

    public sealed class Layout
    {
        public string SchemaVersion { get; init; }
        public string FactoryId { get; init; }
        public string Name { get; init; }
        public string ConfigVersion { get; init; }
        public double StepS { get; init; }
        public IReadOnlyList<AreaLayout> Areas { get; init; }
        public IReadOnlyList<MachineLayout> Machines { get; init; }
        public IReadOnlyList<ConveyorLayout> Conveyors { get; init; }
        public IReadOnlyList<BufferLayout> Buffers { get; init; }
        public IReadOnlyList<SensorLayout> Sensors { get; init; }
        public IReadOnlyList<EngineerLayout> Engineers { get; init; }
    }

    public sealed class ScenarioInfo
    {
        public string ScenarioId { get; init; }
        public string Title { get; init; }
        public string Description { get; init; }
        public long Seed { get; init; }
        public double DurationS { get; init; }
    }

    // --- Answers of the REST API --------------------------------------------------------------

    public sealed class HistoryPoint
    {
        public double FromS { get; init; }
        public double ToS { get; init; }
        public int Samples { get; init; }
        public double? Mean { get; init; }
        public double? Minimum { get; init; }
        public double? Maximum { get; init; }
        public double? ExpectedMean { get; init; }
    }

    public sealed class ReadingHistory
    {
        public string RunId { get; init; }
        public string SensorId { get; init; }
        public string Unit { get; init; }
        public int BucketSteps { get; init; }
        public long AsOfSequence { get; init; }
        public IReadOnlyList<HistoryPoint> Points { get; init; }
    }

    public sealed class EventHistory
    {
        public string RunId { get; init; }
        public long AsOfSequence { get; init; }

        /// <summary>Newest first.</summary>
        public IReadOnlyList<FactoryEvent> Events { get; init; }

        public bool More { get; init; }
    }

    public sealed class GraphNode
    {
        public string NodeId { get; init; }
        public string Label { get; init; }
        public string Caption { get; init; }
        public JObject Properties { get; init; }
    }

    public sealed class GraphEdge
    {
        public string Source { get; init; }
        public string Target { get; init; }
        public string Type { get; init; }
    }

    public sealed class GraphNeighbourhood
    {
        public string AssetId { get; init; }
        public string RunId { get; init; }
        public ProjectionStatus Projection { get; init; }
        public IReadOnlyList<GraphNode> Nodes { get; init; }
        public IReadOnlyList<GraphEdge> Edges { get; init; }
    }

    public sealed class CommandAccepted
    {
        public string CommandId { get; init; }
        public string RunId { get; init; }
        public CommandStatus Status { get; init; }
    }

    public sealed class CommandState
    {
        public string CommandId { get; init; }
        public string RunId { get; init; }
        public string Origin { get; init; }
        public string Action { get; init; }
        public string AssetId { get; init; }
        public JObject Parameters { get; init; }
        public CommandStatus Status { get; init; }
        public string Reason { get; init; }
        public double? DecidedAtS { get; init; }
        public long? DecidedSequence { get; init; }
    }

    /// <summary>What an answer of the assistant rests on.</summary>
    public sealed class Evidence
    {
        public string Source { get; init; }
        public EvidenceKind Kind { get; init; }
        public string Title { get; init; }
        public string Query { get; init; }
        public JObject Parameters { get; init; }

        /// <summary>The first rows. `RowCount` says how many there were.</summary>
        public IReadOnlyList<JObject> Rows { get; init; }

        public int RowCount { get; init; }
        public long? AsOfSequence { get; init; }
        public double? AsOfTimeS { get; init; }
    }

    public sealed class ChatAnswer
    {
        public string SessionId { get; init; }

        /// <summary>Who planned this answer. In LLM mode the demo router can step in.</summary>
        public AiMode Mode { get; init; }

        /// <summary>`template`, `generated_cypher` or `none`.</summary>
        public string Path { get; init; }

        public ChatOutcome Outcome { get; init; }
        public string Label { get; init; }
        public string Intent { get; init; }
        public IReadOnlyList<string> AssetIds { get; init; }
        public string Answer { get; init; }
        public IReadOnlyList<string> Observed { get; init; }
        public IReadOnlyList<string> Inferred { get; init; }
        public IReadOnlyList<string> SimulatorOnly { get; init; }
        public IReadOnlyList<string> Notes { get; init; }
        public string RunId { get; init; }
        public long? AsOfSequence { get; init; }
        public double? AsOfTimeS { get; init; }
        public IReadOnlyList<string> Suggestions { get; init; }
        public IReadOnlyList<Evidence> Evidence { get; init; }
    }

    public sealed class AssistantInfo
    {
        public AiMode Mode { get; init; }
        public string Label { get; init; }
        public string Model { get; init; }
        public bool GeneratedCypher { get; init; }
        public int MaxQuestionChars { get; init; }
        public IReadOnlyList<string> SuggestedQuestions { get; init; }
        public string Problem { get; init; }
    }

    // --- Requests. Null values are left out. --------------------------------------------------

    public sealed class ChatRequest
    {
        public string Question { get; init; }

        /// <summary>From the last answer, so that a question can refer to it.</summary>
        public string SessionId { get; init; }

        public string SelectedAssetId { get; init; }
    }

    public sealed class StartRunRequest
    {
        public string ScenarioId { get; init; }
        public long? Seed { get; init; }
    }

    public sealed class PaceRequest
    {
        public double Pace { get; init; }
    }

    /// <summary>`StopAsset`, `StartAsset`, `SetSpeed` or `SetCoolantBoost`.</summary>
    public sealed class CommandRequest
    {
        public string Action { get; init; }
        public string AssetId { get; init; }
        public double? SpeedRatio { get; init; }
        public double? Boost { get; init; }
        public string RunId { get; init; }
    }

    public sealed class FaultRequest
    {
        public string FailureMode { get; init; }
        public string AssetId { get; init; }
        public string SensorId { get; init; }
        public string RunId { get; init; }
    }
}
