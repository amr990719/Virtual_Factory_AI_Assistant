using System;

namespace Factory.Client
{
    /// <summary>
    /// The simulated time on the screen. It runs a little more than one step behind the backend, so
    /// that there is always a committed step to move towards, and never overtakes it.
    /// </summary>
    public sealed class PresentationClock
    {
        const double JitterSteps = 0.1;
        const double JitterWallS = 0.04; // messages arrive this much too late now and then
        const double Smoothing = 0.1; // weight of a new arrival in the estimated offset
        const double Correction = 2.0; // per wall-clock second, relative to the error
        const double MinimumSettlingPace = 2.0;

        double _wall;
        double _latest;
        double _pace;
        double _offset; // simulated time minus pace × wall time, as the messages arrive
        bool _tracking;

        /// <summary>Simulated seconds that are shown.</summary>
        public double Time { get; private set; }

        /// <summary>How far the last `Advance` moved it.</summary>
        public double Delta { get; private set; }

        /// <summary>Start anew, for example after a snapshot.</summary>
        public void Reset(double time)
        {
            Time = time;
            Delta = 0;
            _latest = time;
            _tracking = false;
        }

        /// <param name="wallDelta">Wall-clock seconds since the last call.</param>
        /// <param name="latest">Simulated time of the latest committed step.</param>
        /// <param name="pace">Simulated seconds per wall-clock second, as the backend says.</param>
        /// <param name="running">The backend's clock advances.</param>
        /// <param name="live">False freezes the picture.</param>
        /// <param name="step">Simulated seconds per step.</param>
        public void Advance(
            double wallDelta, double latest, double pace, bool running, bool live, double step)
        {
            var before = Time;
            _wall += wallDelta;
            if (!live)
                _tracking = false;
            else if (running)
                Follow(wallDelta, latest, pace, step);
            else
                Settle(wallDelta, latest, pace);
            _latest = latest;
            Delta = Time - before;
        }

        void Follow(double wallDelta, double latest, double pace, double step)
        {
            if (!_tracking || pace != _pace)
            {
                _tracking = true;
                _pace = pace;
                _offset = latest - pace * _wall;
            }
            else if (latest > _latest)
            {
                _offset += Smoothing * (latest - pace * _wall - _offset);
            }
            var behind = step * (1 + JitterSteps) + pace * JitterWallS;
            var target = Math.Min(pace * _wall + _offset - behind, latest);
            if (target - Time > Math.Max(5 * step, 2 * pace))
                Time = target; // after a long hitch, skip poses instead of racing through them
            var speed = pace + Correction * (target - Time);
            Time = Math.Min(Time + wallDelta * Math.Clamp(speed, 0, 3 * pace), latest);
        }

        /// <summary>Factory time stands still: finish the last step, then stop exactly on it.</summary>
        void Settle(double wallDelta, double latest, double pace)
        {
            _tracking = false;
            Time = Math.Min(Time + wallDelta * Math.Max(pace, MinimumSettlingPace), latest);
        }
    }
}
