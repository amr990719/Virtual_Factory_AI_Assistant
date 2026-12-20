using System;
using System.Collections.Generic;
using Factory.Contract;

namespace Factory.Client
{
    /// <summary>One committed step with lookups by ID. Never changes.</summary>
    public sealed class Frame
    {
        readonly Dictionary<string, Machine> _machines = new();
        readonly Dictionary<string, Sensor> _sensors = new();
        readonly Dictionary<string, Workpiece> _parts = new();
        readonly Dictionary<string, EngineerState> _engineers = new();

        public Frame(Snapshot snapshot)
        {
            Snapshot = snapshot;
            foreach (var machine in snapshot.Machines)
                _machines[machine.AssetId] = machine;
            foreach (var sensor in snapshot.Sensors)
                _sensors[sensor.SensorId] = sensor;
            foreach (var part in snapshot.Workpieces)
                _parts[part.PartId] = part;
            foreach (var engineer in snapshot.Engineers)
                _engineers[engineer.EngineerId] = engineer;
        }

        public Snapshot Snapshot { get; }
        public string RunId => Snapshot.Run.RunId;
        public long Sequence => Snapshot.Sequence;
        public double Time => Snapshot.SimulatedTimeS;

        public Machine Machine(string id) => Find(_machines, id);
        public Sensor Sensor(string id) => Find(_sensors, id);
        public Workpiece Part(string id) => Find(_parts, id);
        public EngineerState Engineer(string id) => Find(_engineers, id);

        public Sensor Sensor(string assetId, SensorKind kind)
        {
            foreach (var sensor in Snapshot.Sensors)
                if (sensor.Kind == kind && sensor.AssetId == assetId)
                    return sensor;
            return null;
        }

        static T Find<T>(Dictionary<string, T> all, string id) where T : class =>
            id != null && all.TryGetValue(id, out var found) ? found : null;
    }

    /// <summary>
    /// What to show now: the last step that has been reached, the one after it if it is known,
    /// and how far in between. States come from `From`. Only positions and progress are blended.
    /// </summary>
    public readonly struct Moment
    {
        public Moment(Frame from, Frame to, double time, double delta, bool live)
        {
            From = from;
            To = to ?? from;
            Time = time;
            Delta = delta;
            Live = live;
            var span = To.Time - From.Time;
            Alpha = span > 0 ? Math.Clamp((time - From.Time) / span, 0, 1) : 0;
        }

        public Frame From { get; }
        public Frame To { get; }

        /// <summary>0 at `From`, 1 at `To`.</summary>
        public double Alpha { get; }

        /// <summary>Simulated seconds that are shown.</summary>
        public double Time { get; }

        /// <summary>Simulated seconds since the previous picture. 0 while factory time stands still.</summary>
        public double Delta { get; }

        /// <summary>False if the connection is lost: the picture is frozen and out of date.</summary>
        public bool Live { get; }

        public double Blend(double from, double to) => from + (to - from) * Alpha;
    }
}
