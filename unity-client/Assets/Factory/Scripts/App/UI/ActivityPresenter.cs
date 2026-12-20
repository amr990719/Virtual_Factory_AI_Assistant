using System;
using System.Collections.Generic;
using System.Linq;
using Factory.Client;
using Factory.Contract;
using UnityEngine.UIElements;

namespace Factory.App
{
    /// <summary>The bottom panel: active alerts, maintenance, and what happened.</summary>
    public sealed class ActivityPresenter
    {
        const int MostEvents = 120;

        /// <summary>The same decision is also reported by another event.</summary>
        static readonly HashSet<string> Repeated = new() { "RuleEvaluated" };

        readonly Label _alertsHeading;
        readonly VisualElement _alerts;
        readonly VisualElement _engineers;
        readonly VisualElement _orders;
        readonly VisualElement _events;
        readonly Label _loopTitle;
        readonly Dictionary<LoopStep, (VisualElement Box, Label Time)> _steps = new();
        readonly Dictionary<string, (VisualElement Box, Label State)> _people = new();
        int _eventsVersion = -1;
        double _eventsUntil = -1;
        string _eventsAsset;

        public ActivityPresenter(VisualElement root)
        {
            _alertsHeading = root.Need<Label>("alertsHeading");
            _alerts = root.Need<VisualElement>("alerts");
            _engineers = root.Need<VisualElement>("engineers");
            _orders = root.Need<VisualElement>("workOrders");
            _events = root.Need<VisualElement>("events");
            _loopTitle = root.Need<Label>("loopTitle");
            var steps = root.Need<VisualElement>("loopSteps");
            foreach (LoopStep step in Enum.GetValues(typeof(LoopStep)))
            {
                var time = new Label("-");
                var box = Elements.Box(
                    "loop-step", Elements.Text("loop-step-name", Texts.Step(step)), time);
                steps.Add(box);
                _steps[step] = (box, time);
            }
        }

        public event Action<string> AssetChosen;

        public int AlertCount { get; private set; }
        public IEnumerable<string> EventLines => Lines(_events);
        public IEnumerable<string> OrderLines => Lines(_orders);
        public bool Reached(LoopStep step) => _steps[step].Box.ClassListContains("loop-step--reached");
        public string EngineerText(string engineerId) => _people[engineerId].State.text;

        static IEnumerable<string> Lines(VisualElement list) =>
            list.Query<Button>().Where(row => row.IsShown()).ToList().Select(
                row => string.Join(" ", row.Query<Label>().ToList().Select(label => label.text)));

        public void OnLayout(Layout layout)
        {
            _engineers.Clear();
            _people.Clear();
            foreach (var engineer in layout.Engineers)
            {
                var state = Elements.Text("engineer-state");
                var box = Elements.Box(
                    "engineer", Elements.Text("engineer-name", engineer.Name), state);
                box.tooltip = "Responsible for " + string.Join(", ", engineer.ResponsibleFor);
                _engineers.Add(box);
                _people[engineer.EngineerId] = (box, state);
            }
        }

        public void Clear()
        {
            _alerts.Clear();
            _orders.Clear();
            _events.Clear();
            _eventsVersion = -1;
            _alertsHeading.text = "Active alerts";
            ShowStory(null);
        }

        /// <param name="selected">The timeline shows this asset's episode, if it had one.</param>
        public void Show(Frame frame, SnapshotStore store, string selected)
        {
            ShowAlerts(frame.Snapshot.Alerts);
            ShowEngineers(frame.Snapshot.Engineers);
            ShowOrders(frame.Snapshot.WorkOrders, frame.Time);
            if (_eventsVersion == store.EventsVersion && _eventsUntil == frame.Time
                && _eventsAsset == selected)
                return;
            _eventsVersion = store.EventsVersion;
            _eventsUntil = frame.Time;
            _eventsAsset = selected;
            ShowStory(LoopStory.Latest(store.Events, frame.Time, selected));
            ShowEvents(store.Events, frame.Time);
        }

        void ShowAlerts(IReadOnlyList<Alert> alerts)
        {
            AlertCount = alerts.Count;
            _alertsHeading.text = alerts.Count == 0 ? "Active alerts" : $"Active alerts ({alerts.Count})";
            Fill(_alerts, alerts, "No active alerts", (row, alert) => row.Set(
                alert.AssetId, StatusIcon.For(alert.Severity), alert.RaisedAtS,
                $"{alert.Severity}{(alert.Basis == Basis.Inferred ? " by the twin" : "")}: " +
                $"{alert.Message} ({Texts.Number(alert.Value, 1)} {alert.Unit}, " +
                $"limit {Texts.Limit(alert.Threshold)})"));
        }

        void ShowEngineers(IReadOnlyList<EngineerState> engineers)
        {
            foreach (var engineer in engineers)
            {
                if (!_people.TryGetValue(engineer.EngineerId, out var shown))
                    continue;
                shown.State.text = Texts.Engineer(engineer) +
                    (engineer.WorkOrderId == null ? "" : $" ({engineer.WorkOrderId})");
                shown.Box.EnableInClassList("engineer--busy", engineer.Phase != EngineerPhase.Home);
            }
        }

        void ShowOrders(IReadOnlyList<WorkOrder> orders, double now) =>
            Fill(_orders, orders, "No open work orders", (row, order) => row.Set(
                order.AssetId, IconShape.Wrench, order.CreatedAtS,
                $"{order.WorkOrderId} {Texts.Sentence(order.Status)}, " +
                $"{Texts.Plain(order.Priority)}. {order.Reason}. " +
                (order.EngineerId == null
                    ? $"Waits for an engineer with the skill {order.RequiredSkill}"
                    : $"Assigned to {_people[order.EngineerId].Box.Q<Label>().text}") +
                (order.ConfirmedCauses.Count > 0
                    ? $". Confirmed: {string.Join(", ", order.ConfirmedCauses.Select(Texts.Plain))}"
                    : order.SuspectedCause != null
                        ? $". Suspected: {Texts.Plain(order.SuspectedCause)}"
                        : "")));

        void ShowStory(LoopStory story)
        {
            _loopTitle.text = story == null
                ? ""
                : $"{story.AssetId} {story.EpisodeId}{(story.Closed ? ", closed" : "")}";
            foreach (var (step, shown) in _steps)
            {
                var time = story?[step];
                shown.Box.EnableInClassList("loop-step--reached", time != null);
                shown.Time.text = time == null ? "-" : Texts.ShortClock(time.Value);
            }
        }

        void ShowEvents(IReadOnlyList<FactoryEvent> events, double until)
        {
            var shown = new List<FactoryEvent>();
            for (var i = events.Count - 1; i >= 0 && shown.Count < MostEvents; i--)
                if (events[i].SimulatedTimeS <= until && !Repeated.Contains(events[i].EventType))
                    shown.Add(events[i]);
            Fill(_events, shown, "Nothing has happened yet", (row, e) => row.Set(
                e.AssetId, IconShape.None, e.SimulatedTimeS,
                $"{Texts.Words(e.EventType)}: {e.Summary}"));
        }

        /// <summary>One line of a list. Clicking it selects the asset.</summary>
        sealed class Line : Button
        {
            readonly Label _time = Elements.Text("item-time");
            readonly StatusIcon _icon = new();
            readonly Label _asset = Elements.Text("item-asset");
            readonly Label _text = Elements.Text("item-text");

            public Line(Action<string> chosen)
            {
                RemoveFromClassList(ussClassName);
                AddToClassList("item");
                Add(_time);
                Add(_icon);
                Add(_asset);
                Add(_text);
                clicked += () => chosen(_asset.text);
            }

            public void Set(string assetId, IconShape icon, double time, string text)
            {
                _time.text = Texts.Clock(time);
                _icon.Shape = icon;
                _icon.ShowIf(icon != IconShape.None);
                _asset.text = assetId ?? "";
                _text.text = text;
            }
        }

        /// <summary>Reuses the lines, so that the scroll position and the focus stay.</summary>
        void Fill<T>(VisualElement list, IReadOnlyList<T> items, string nothing, Action<Line, T> show)
        {
            if (list.Q(className: "nothing") is not { } empty)
                list.Add(empty = Elements.Text("nothing", nothing));
            empty.ShowIf(items.Count == 0);
            var lines = list.Query<Line>().ToList();
            for (var i = lines.Count; i < items.Count; i++)
            {
                var line = new Line(asset => AssetChosen?.Invoke(asset));
                list.Add(line);
                lines.Add(line);
            }
            for (var i = 0; i < lines.Count; i++)
            {
                lines[i].ShowIf(i < items.Count);
                if (i < items.Count)
                    show(lines[i], items[i]);
            }
        }
    }
}
