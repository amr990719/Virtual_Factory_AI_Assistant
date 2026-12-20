using System;
using System.Collections.Generic;
using Factory.Contract;

namespace Factory.Client
{
    /// <summary>One point of a chart. A value is null where nothing was measured.</summary>
    public readonly struct ReadingPoint
    {
        public ReadingPoint(double time, double? value, double? expected)
        {
            Time = time;
            Value = value;
            Expected = expected;
        }

        public double Time { get; }
        public double? Value { get; }
        public double? Expected { get; }
    }

    /// <summary>
    /// The recent readings of a sensor: what the backend has stored, followed by the live steps.
    /// </summary>
    public sealed class SensorHistory
    {
        /// <summary>Simulated seconds that are kept.</summary>
        public const double WindowS = 600;

        readonly List<ReadingPoint> _points = new();

        public SensorHistory(string sensorId) => SensorId = sensorId;

        public string SensorId { get; }

        /// <summary>Oldest first.</summary>
        public IReadOnlyList<ReadingPoint> Points => _points;

        /// <summary>Goes up with every change.</summary>
        public int Version { get; private set; }

        public void Add(Frame frame)
        {
            var sensor = frame.Sensor(SensorId);
            if (sensor == null || (_points.Count > 0 && _points[^1].Time >= frame.Time))
                return;
            // A stale signal repeats its last sample. That isn't a measurement.
            _points.Add(new ReadingPoint(
                frame.Time, sensor.Quality == Quality.Good ? sensor.Value : null, sensor.Expected));
            Trim(frame.Time);
            Version++;
        }

        /// <summary>The stored readings take the place of everything that they cover.</summary>
        public void Load(ReadingHistory stored)
        {
            if (stored.SensorId != SensorId)
                throw new ArgumentException($"{stored.SensorId} isn't {SensorId}");
            if (stored.Points.Count == 0)
                return;
            var until = stored.Points[^1].ToS;
            _points.RemoveAll(p => p.Time <= until);
            var older = new List<ReadingPoint>(stored.Points.Count);
            foreach (var point in stored.Points)
                older.Add(new ReadingPoint(point.ToS, point.Mean, point.ExpectedMean));
            _points.InsertRange(0, older);
            Trim(_points[^1].Time);
            Version++;
        }

        void Trim(double now) => _points.RemoveAll(p => p.Time < now - WindowS);
    }
}
