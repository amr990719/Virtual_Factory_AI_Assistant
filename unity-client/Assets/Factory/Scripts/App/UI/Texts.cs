using System;
using System.Globalization;
using System.Text;
using Factory.Client;
using Factory.Contract;

namespace Factory.App
{
    /// <summary>How the contract's values read in the interface.</summary>
    public static class Texts
    {
        static readonly CultureInfo Culture = CultureInfo.InvariantCulture;

        public static string Clock(double simulatedS)
        {
            var total = (long)Math.Floor(simulatedS);
            return $"{total / 3600:00}:{total / 60 % 60:00}:{total % 60:00}";
        }

        /// <summary>Without the hours, as long as there are none.</summary>
        public static string ShortClock(double simulatedS) =>
            simulatedS < 3600 ? Clock(simulatedS)[3..] : Clock(simulatedS);

        public static string Limit(double value) => value.ToString("0.##", Culture);

        public static string Duration(double seconds) =>
            seconds < 60 ? $"{Number(seconds, 0)} s"
            : seconds < 3600 ? $"{Math.Floor(seconds / 60)} min {Number(Math.Floor(seconds % 60), 0)} s"
            : $"{Math.Floor(seconds / 3600)} h {Math.Floor(seconds / 60 % 60)} min";

        public static string Number(double value, int decimals) =>
            value.ToString("N" + decimals, Culture);

        public static string Percent(double ratio) => Number(ratio * 100, 0) + " %";

        public static int Decimals(SensorKind kind) => kind switch
        {
            SensorKind.Temperature => 1,
            _ => 2,
        };

        public static string KindOf(SensorKind kind) => kind switch
        {
            SensorKind.Temperature => "Temperature",
            SensorKind.Vibration => "Vibration",
            SensorKind.MotorCurrent => "Motor current",
            SensorKind.BeltSpeed => "Belt speed",
            _ => "Reading",
        };

        /// <summary>The value with its unit, or what is wrong with the signal.</summary>
        public static string Reading(Sensor sensor)
        {
            if (sensor?.Value == null || sensor.Quality is Quality.Missing or Quality.Unknown)
                return "no signal";
            var text = $"{Number(sensor.Value.Value, Decimals(sensor.Kind))} {sensor.Unit}";
            return sensor.Quality == Quality.Stale ? text + " (stale)" : text;
        }

        public static string State(OperatingState state) => state switch
        {
            OperatingState.Idle => "Idle",
            OperatingState.Running => "Running",
            OperatingState.Blocked => "Blocked",
            OperatingState.Starved => "Starved",
            OperatingState.Stopped => "Stopped",
            OperatingState.Maintenance => "Maintenance",
            _ => "Unknown",
        };

        /// <summary>The badge. An advisory says what the twin suspects.</summary>
        public static string HealthOf(Machine machine, Snapshot snapshot) => machine.Health switch
        {
            Health.Normal => "Normal",
            Health.Advisory => $"Twin: {Suspicion(machine, snapshot)} suspected",
            Health.Warning => "Warning",
            Health.Critical => "Critical",
            _ => "Health unknown",
        };

        static string Suspicion(Machine machine, Snapshot snapshot)
        {
            foreach (var alert in snapshot.Alerts)
                if (alert.AssetId == machine.AssetId && alert.Severity == Severity.Advisory
                                                     && alert.SuspectedCause != null)
                    return Cause(alert.SuspectedCause);
            return "deviation";
        }

        /// <summary>A failure mode in one or two words.</summary>
        public static string Cause(string failureMode) => failureMode switch
        {
            "COOLING_DEGRADED" or "COOLING_FAILURE" => "cooling",
            "BEARING_WEAR" => "bearing wear",
            "CONVEYOR_JAM" => "jam",
            "SENSOR_DROPOUT" => "sensor dropout",
            null => "nothing",
            _ => Plain(failureMode),
        };

        /// <summary>`no_active_warning` or `NO_FAULT_FOUND` as words.</summary>
        public static string Plain(string code) => code.Replace('_', ' ').ToLowerInvariant();

        public static string Sentence(string code)
        {
            var plain = Plain(code);
            return plain.Length == 0 ? plain : char.ToUpperInvariant(plain[0]) + plain[1..];
        }

        /// <summary>`WorkOrderChanged` as "Work order changed".</summary>
        public static string Words(string name)
        {
            var text = new StringBuilder();
            foreach (var c in name)
            {
                if (char.IsUpper(c) && text.Length > 0)
                    text.Append(' ').Append(char.ToLowerInvariant(c));
                else
                    text.Append(c);
            }
            return text.ToString();
        }

        public static string Phase(EngineerPhase phase) => phase switch
        {
            EngineerPhase.Home => "In the maintenance room",
            EngineerPhase.WalkingToAsset => "Walking to",
            EngineerPhase.Inspecting => "Inspecting",
            EngineerPhase.AwaitingDecision => "Awaiting a decision at",
            EngineerPhase.Repairing => "Repairing",
            EngineerPhase.Returning => "Walking back",
            _ => "Unknown",
        };

        public static string Engineer(EngineerState engineer)
        {
            var text = Phase(engineer.Phase);
            return engineer.AssetId != null && engineer.Phase is EngineerPhase.WalkingToAsset
                or EngineerPhase.Inspecting or EngineerPhase.AwaitingDecision or EngineerPhase.Repairing
                ? $"{text} {engineer.AssetId}"
                : text;
        }

        public static string RestartCheck(string check) => check switch
        {
            "repair_complete" => "Repair complete",
            "readings_valid" => "Readings valid",
            "cooled_down" => "Cooled down",
            "no_active_warning" => "No active warning",
            "engineer_clear" => "Engineer clear of the machine",
            "not_locked_out" => "Maintenance lock removed",
            "no_manual_stop" => "No manual stop",
            _ => Sentence(check),
        };

        public static string Step(LoopStep step) => step switch
        {
            LoopStep.WorkOrder => "Work order",
            LoopStep.InterlockCheck => "Interlocks",
            _ => step.ToString(),
        };

        /// <summary>The connection, and what the backend says about itself.</summary>
        public static string Connection(
            ConnectionState connection, RuntimeStatus status, out IconShape icon)
        {
            icon = IconShape.Warning;
            switch (connection)
            {
                case ConnectionState.Connecting:
                    return "Connecting";
                case ConnectionState.Waiting:
                    return "Disconnected";
                case ConnectionState.Incompatible:
                    icon = IconShape.Critical;
                    return "Incompatible backend";
                case ConnectionState.Closed:
                    return "Not connected";
            }
            switch (status?.State)
            {
                case RuntimeState.Running:
                    icon = IconShape.Good;
                    return "Live";
                case RuntimeState.Paused:
                    icon = IconShape.Paused;
                    return "Live, paused";
                case RuntimeState.Starting:
                    return "Backend is starting";
                case RuntimeState.WaitingForStorage:
                    return "Waiting for storage";
                case RuntimeState.Halted:
                    icon = IconShape.Critical;
                    return "Simulation halted";
                case RuntimeState.Stopped:
                    icon = IconShape.Critical;
                    return "Backend is shutting down";
                default:
                    return "Live";
            }
        }

        public static string GraphLag(ProjectionStatus projection)
        {
            if (projection == null)
                return "unknown";
            if (!projection.Available)
                return "not available";
            if (projection.ProjectedSequence == null || projection.LagSteps == null)
                return "run not in the graph yet";
            return projection.LagSteps == 1 ? "1 step behind" : $"{projection.LagSteps} steps behind";
        }

        public static string Ai(AiMode? mode) => mode switch
        {
            AiMode.Unavailable => "not available",
            AiMode.Demo => "demo mode",
            AiMode.Llm => "language model",
            _ => "unknown",
        };
    }
}
