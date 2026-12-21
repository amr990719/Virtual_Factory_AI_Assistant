namespace Factory.Contract
{
    // A minor version of the contract may add values. They are read as Unknown.

    public enum AssetType { Unknown, Cnc, Robot, Conveyor }

    public enum OperatingState { Unknown, Idle, Running, Blocked, Starved, Stopped, Maintenance }

    /// <summary>`Unknown` is also a health of the contract: the twin can't tell.</summary>
    public enum Health { Unknown, Normal, Advisory, Warning, Critical }

    public enum SensorKind { Unknown, Temperature, Vibration, MotorCurrent, BeltSpeed }

    public enum Quality { Unknown, Good, Missing, Stale }

    public enum PartStage
    {
        Unknown,
        RawBuffer,
        Machining,
        CncOutput,
        Transfer,
        AssemblyBuffer,
        Assembly,
        RobotOutput,
        Outbound,
        Finished,
        Scrapped,
    }

    public enum EngineerPhase
    {
        Unknown,
        Home,
        WalkingToAsset,
        Inspecting,
        AwaitingDecision,
        Repairing,
        Returning,
    }

    public enum Severity { Unknown, Advisory, Warning, Critical }

    public enum Basis { Unknown, Observed, Inferred }

    public enum RuntimeState { Unknown, Starting, Running, Paused, WaitingForStorage, Halted, Stopped }

    public enum AiMode { Unknown, Unavailable, Demo, Llm }

    public enum ChatOutcome { Unknown, Answered, Clarify, Refused, Unsupported, Unavailable }

    public enum EvidenceKind { Unknown, Template, GeneratedCypher, Tool }

    public enum CommandStatus { Unknown, Queued, Applied, Rejected }

    public enum MessageType { Unknown, Snapshot, Update, Status }
}
