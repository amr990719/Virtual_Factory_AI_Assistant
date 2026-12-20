using System;
using System.Collections.Generic;
using Factory.Contract;

namespace Factory.Client
{
    public enum Applied
    {
        /// <summary>Everything was replaced. Interpolation has to start anew.</summary>
        Replaced,

        /// <summary>The next step of the same run.</summary>
        Added,

        /// <summary>Only the runtime status changed.</summary>
        StatusOnly,

        /// <summary>An old or repeated step. Ignored.</summary>
        Outdated,

        /// <summary>Steps are missing. Ignored: a new snapshot is needed.</summary>
        Gap,
    }

    /// <summary>
    /// Keeps the committed steps that still have to be shown, and the run's recent events.
    /// Decides which messages count. Use it from one thread only.
    /// </summary>
    public sealed class SnapshotStore
    {
        public const int MaxFrames = 120;
        public const int MaxEvents = 500;

        readonly List<Frame> _frames = new();
        readonly List<FactoryEvent> _events = new();
        readonly HashSet<string> _eventIds = new();

        /// <summary>A different run is shown now. The old run's presentation must go.</summary>
        public event Action<RunInfo> RunChanged;

        public RuntimeStatus Status { get; private set; }
        public Frame Latest => _frames.Count == 0 ? null : _frames[^1];
        public int FrameCount => _frames.Count;

        /// <summary>Oldest first.</summary>
        public IReadOnlyList<FactoryEvent> Events => _events;

        /// <summary>Goes up whenever `Events` changes.</summary>
        public int EventsVersion { get; private set; }

        public Applied Apply(LiveMessage message)
        {
            switch (message.Type)
            {
                case MessageType.Status:
                    Status = message.Status;
                    return Applied.StatusOnly;
                case MessageType.Snapshot:
                    return Replace(message);
                default:
                    return Add(message);
            }
        }

        /// <summary>Forget everything, for example because another backend is used now.</summary>
        public void Clear()
        {
            Status = null;
            _frames.Clear();
            ClearEvents();
        }

        /// <summary>Events from before this client was connected. Those of another run don't fit.</summary>
        public void AddEarlier(string runId, IReadOnlyList<FactoryEvent> events)
        {
            if (Latest?.RunId == runId)
                AddEvents(events);
        }

        Applied Replace(LiveMessage message)
        {
            var frame = new Frame(message.Snapshot);
            var newRun = Latest == null || Latest.RunId != frame.RunId;
            Status = message.Status;
            _frames.Clear();
            _frames.Add(frame);
            if (newRun)
                ClearEvents();
            AddEvents(message.Events);
            if (newRun)
                RunChanged?.Invoke(message.Snapshot.Run);
            return Applied.Replaced;
        }

        Applied Add(LiveMessage message)
        {
            var latest = Latest;
            var snapshot = message.Snapshot;
            if (latest == null || latest.RunId != snapshot.Run.RunId)
                return Applied.Gap;
            if (snapshot.Sequence <= latest.Sequence)
                return Applied.Outdated;
            if (snapshot.Sequence != latest.Sequence + 1)
                return Applied.Gap;
            Status = message.Status;
            _frames.Add(new Frame(snapshot));
            if (_frames.Count > MaxFrames)
                _frames.RemoveAt(0);
            AddEvents(message.Events);
            return Applied.Added;
        }

        /// <summary>The steps around this simulated time. Forgets the ones before it.</summary>
        public Moment At(double time, double delta, bool live)
        {
            if (_frames.Count == 0)
                throw new InvalidOperationException("No step has arrived yet");
            var index = 0;
            while (index + 1 < _frames.Count && _frames[index + 1].Time <= time)
                index++;
            _frames.RemoveRange(0, index);
            return new Moment(_frames[0], _frames.Count > 1 ? _frames[1] : null, time, delta, live);
        }

        void ClearEvents()
        {
            _events.Clear();
            _eventIds.Clear();
            EventsVersion++;
        }

        void AddEvents(IReadOnlyList<FactoryEvent> events)
        {
            var before = _events.Count;
            foreach (var e in events)
                if (_eventIds.Add(e.EventId)) // a snapshot repeats events that we already have
                    _events.Add(e);
            if (_events.Count == before)
                return;
            _events.Sort((a, b) => a.Sequence != b.Sequence
                ? a.Sequence.CompareTo(b.Sequence)
                : a.Index.CompareTo(b.Index));
            var surplus = Math.Max(0, _events.Count - MaxEvents);
            for (var i = 0; i < surplus; i++)
                _eventIds.Remove(_events[i].EventId);
            _events.RemoveRange(0, surplus);
            EventsVersion++;
        }
    }
}
