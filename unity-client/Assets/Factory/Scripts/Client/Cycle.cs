using System;
using System.Collections.Generic;
using Factory.Contract;

namespace Factory.Client
{
    /// <summary>Where a machine is in its cycle. `Active` is false between cycles.</summary>
    public readonly struct CyclePoint
    {
        public CyclePoint(string cycleId, string partId, string phase, double progress, double share)
        {
            CycleId = cycleId;
            PartId = partId;
            Phase = phase;
            Progress = progress;
            Share = share;
        }

        public bool Active => CycleId != null;
        public string CycleId { get; }

        /// <summary>The part that belongs to this cycle.</summary>
        public string PartId { get; }

        public string Phase { get; }

        /// <summary>0 to 1 within the phase.</summary>
        public double Progress { get; }

        /// <summary>0 to 1 within the whole cycle, weighted with the nominal durations.</summary>
        public double Share { get; }
    }

    /// <summary>The phases of a type of machine, in order.</summary>
    public sealed class Cycle
    {
        // Durations vary by a few percent, so a step can do a little more than its length.
        const double MostPerStep = 1.5;

        readonly IReadOnlyList<CyclePhase> _phases;
        readonly double _length;
        readonly double _step;

        /// <param name="step">Simulated seconds per step.</param>
        public Cycle(IReadOnlyList<CyclePhase> phases, double step)
        {
            _phases = phases;
            _step = step;
            foreach (var phase in phases)
                _length += phase.DurationS;
        }

        /// <summary>The cycle of one committed state.</summary>
        public CyclePoint Of(Machine machine) =>
            machine?.CycleId == null ? default : At(machine, Position(machine));

        /// <summary>
        /// Between two committed steps. If a cycle ended in between, its rest comes first and then
        /// the beginning of the next one, so no pose is skipped and none is invented.
        /// </summary>
        public CyclePoint Between(Machine from, Machine to, double alpha)
        {
            var active = from?.CycleId != null;
            var next = to?.CycleId != null;
            if (!active && !next)
                return default;
            if (active && next && from.CycleId == to.CycleId)
            {
                var start = Position(from);
                return At(from, start + (Math.Max(start, Position(to)) - start) * alpha);
            }
            var rest = active ? _length - Position(from) : 0;
            if (rest > MostPerStep * _step)
                return At(from, Position(from)); // given up, for example because the part is scrap
            var begun = next ? Position(to) : 0;
            var done = (rest + begun) * alpha;
            if (active && (done < rest || !next))
                return At(from, _length - rest + done);
            return At(to, done - rest);
        }

        double Position(Machine machine)
        {
            if (machine.Phase == null)
                return _length; // the work is done and the part waits until there is space for it
            var position = 0.0;
            foreach (var phase in _phases)
            {
                if (phase.Name == machine.Phase)
                    return position + phase.DurationS * Math.Clamp(machine.PhaseProgress ?? 0, 0, 1);
                position += phase.DurationS;
            }
            return 0; // a phase that the layout doesn't know
        }

        CyclePoint At(Machine machine, double position)
        {
            var share = _length > 0 ? Math.Clamp(position / _length, 0, 1) : 0;
            var left = Math.Clamp(position, 0, _length);
            for (var i = 0; i < _phases.Count; i++)
            {
                var phase = _phases[i];
                if (left < phase.DurationS || i == _phases.Count - 1)
                    return new CyclePoint(machine.CycleId, machine.PartId, phase.Name,
                        phase.DurationS > 0 ? Math.Min(1, left / phase.DurationS) : 1, share);
                left -= phase.DurationS;
            }
            return new CyclePoint(machine.CycleId, machine.PartId, machine.Phase,
                Math.Clamp(machine.PhaseProgress ?? 0, 0, 1), share);
        }
    }
}
