using System.Collections.Generic;
using Factory.Contract;
using Newtonsoft.Json.Linq;

namespace Factory.Client
{
    public enum LoopStep
    {
        Advisory,
        Warning,
        Derate,
        Trip,
        WorkOrder,
        Inspection,
        Repair,
        Cooldown,
        InterlockCheck,
        Restart,
    }

    /// <summary>
    /// How far one fault episode got in the closed loop, and when. It only repeats what the
    /// backend's events say. A step that didn't happen, such as derating in a jam, has no time.
    /// </summary>
    public sealed class LoopStory
    {
        static readonly int Steps = System.Enum.GetValues(typeof(LoopStep)).Length;

        readonly double?[] _times = new double?[Steps];
        bool _wasHot; // otherwise there was nothing to cool down

        LoopStory(string episodeId, string assetId)
        {
            EpisodeId = episodeId;
            AssetId = assetId;
        }

        public string EpisodeId { get; }
        public string AssetId { get; }

        /// <summary>The episode is over.</summary>
        public bool Closed { get; private set; }

        /// <summary>Simulated time of the step, or null if it hasn't happened.</summary>
        public double? this[LoopStep step] => _times[(int)step];

        /// <summary>The story of the latest episode, or null if there was none.</summary>
        /// <param name="assetId">Prefer this asset's episodes, if it had any.</param>
        /// <param name="events">Oldest first.</param>
        /// <param name="until">Ignore what is later than this simulated time.</param>
        public static LoopStory Latest(
            IReadOnlyList<FactoryEvent> events, double until, string assetId = null)
        {
            LoopStory story = null;
            LoopStory preferred = null;
            foreach (var e in events)
            {
                if (e.SimulatedTimeS > until)
                    break;
                if (e.EventType == "EpisodeOpened")
                {
                    story = new LoopStory(e.CorrelationId, e.AssetId);
                    if (e.AssetId == assetId)
                        preferred = story;
                }
                else if (e.CorrelationId != null && e.CorrelationId == story?.EpisodeId)
                {
                    story.Add(e);
                }
                else if (e.CorrelationId != null && e.CorrelationId == preferred?.EpisodeId)
                {
                    preferred.Add(e); // another episode began meanwhile
                }
            }
            return preferred ?? story;
        }

        void Add(FactoryEvent e)
        {
            switch (e.EventType)
            {
                case "AlertRaised":
                    var severity = (string)e.Payload?["alert"]?["severity"];
                    if (severity == "ADVISORY")
                        Reach(LoopStep.Advisory, e);
                    else if (severity == "WARNING")
                        Reach(LoopStep.Warning, e);
                    break;
                case "ControlDecision":
                    Decide(e);
                    break;
                case "WorkOrderChanged":
                    Reach(LoopStep.WorkOrder, e);
                    break;
                case "MaintenanceProgress":
                    var progress = (string)e.Payload?["progress"];
                    if (progress == "ENGINEER_ARRIVED")
                        Reach(LoopStep.Inspection, e);
                    else if (progress == "REPAIR_STARTED")
                        Reach(LoopStep.Repair, e);
                    break;
                case "RestartEvaluated":
                    var cool = (bool?)(e.Payload?["checks"] as JObject)?["cooled_down"];
                    if (cool == false)
                        _wasHot = true;
                    else if (cool == true && _wasHot)
                        Reach(LoopStep.Cooldown, e);
                    if ((bool?)e.Payload?["allowed"] == true)
                        Reach(LoopStep.InterlockCheck, e);
                    break;
                case "EpisodeClosed":
                    Closed = true;
                    break;
            }
        }

        void Decide(FactoryEvent e)
        {
            switch ((string)e.Payload?["action"])
            {
                case "SetSpeed" when (double?)e.Payload["value"] < 1:
                    Reach(LoopStep.Derate, e);
                    break;
                case "StopAsset":
                    Reach(LoopStep.Trip, e);
                    break;
                case "StartAsset":
                    Reach(LoopStep.Restart, e);
                    break;
            }
        }

        void Reach(LoopStep step, FactoryEvent e) => _times[(int)step] ??= e.SimulatedTimeS;
    }
}
