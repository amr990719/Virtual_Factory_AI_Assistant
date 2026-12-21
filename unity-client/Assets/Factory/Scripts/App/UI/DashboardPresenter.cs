using System;
using Factory.Client;
using Factory.Contract;
using UnityEngine;
using UnityEngine.UIElements;

namespace Factory.App
{
    /// <summary>
    /// The interface around the floor. Passes the shown moment on to the panels, so all of them
    /// agree with each other and with the picture.
    /// </summary>
    public sealed class DashboardPresenter : IDisposable
    {
        readonly FactoryConnection _connection;
        readonly Session _session;
        readonly FactoryFloor _floor;
        readonly SelectionController _selection;
        readonly CameraRig _rig;
        readonly VisualElement _root;
        readonly VisualElement _dashboard;
        readonly VisualElement _view;
        readonly VisualElement _rightPanel;
        readonly Label _factoryName;
        readonly Label _run;
        readonly Label _seed;
        readonly Label _clock;
        readonly StatusIcon _connectionIcon;
        readonly Label _connectionText;
        readonly Label _graphLag;
        readonly Label _aiMode;
        readonly VisualElement _banner;
        readonly StatusIcon _bannerIcon;
        readonly Label _bannerTitle;
        readonly Label _bannerText;
        readonly Button _graphSize;
        readonly (Button Tab, VisualElement Page)[] _tabs;
        Frame _shown;
        bool _shownLive;

        public DashboardPresenter(VisualElement root, FactoryConnection connection, Session session,
            FactoryFloor floor, SelectionController selection, CameraRig rig)
        {
            _root = root;
            _connection = connection;
            _session = session;
            _floor = floor;
            _selection = selection;
            _rig = rig;
            root.pickingMode = PickingMode.Ignore;
            _dashboard = root.Need<VisualElement>("dashboard");
            _view = root.Need<VisualElement>("view");
            _rightPanel = root.Need<VisualElement>("rightPanel");
            _factoryName = root.Need<Label>("factoryName");
            _run = root.Need<Label>("runValue");
            _seed = root.Need<Label>("seedValue");
            _clock = root.Need<Label>("clockValue");
            _connectionIcon = root.Need<StatusIcon>("connectionIcon");
            _connectionText = root.Need<Label>("connectionValue");
            _graphLag = root.Need<Label>("graphLagValue");
            _aiMode = root.Need<Label>("aiModeValue");
            _banner = root.Need<VisualElement>("banner");
            _bannerIcon = root.Need<StatusIcon>("bannerIcon");
            _bannerTitle = root.Need<Label>("bannerTitle");
            _bannerText = root.Need<Label>("bannerText");
            _graphSize = root.Need<Button>("graphSizeButton");

            Toasts = new Toasts(root.Need<VisualElement>("toasts"));
            Desk = new CommandDesk(connection, Toasts);
            Controls = new ControlsPresenter(root, connection, Desk, Toasts);
            Overview = new OverviewPresenter(root);
            Asset = new AssetPanelPresenter(root, connection, Desk);
            Graph = new GraphPanelPresenter(root, connection);
            Chat = new ChatPresenter(root, connection, () => _selection.Selected);
            Activity = new ActivityPresenter(root);
            Labels = new FloorLabels(root.Need<VisualElement>("labels"));
            Settings = new SettingsPresenter(root, session);

            _tabs = new[]
            {
                (root.Need<Button>("assetTab"), root.Need<VisualElement>("assetPage")),
                (root.Need<Button>("graphTab"), root.Need<VisualElement>("graphPage")),
                (root.Need<Button>("assistantTab"), root.Need<VisualElement>("assistantPage")),
            };
            for (var i = 0; i < _tabs.Length; i++)
            {
                var index = i;
                _tabs[i].Tab.clicked += () => OpenTab(index);
            }
            OpenTab(0);
            _graphSize.clicked += ToggleGraphSize;
            root.Need<Button>("overviewButton").clicked += rig.ShowOverview;

            Overview.AssetChosen += selection.Select;
            Activity.AssetChosen += selection.Focus;
            Graph.AssetChosen += selection.Select;
            Asset.FocusRequested += selection.Focus;
            Settings.ReconnectRequested += () => ReconnectRequested?.Invoke();
            selection.Changed += OnSelected;
            rig.IsOverInterface = IsOverInterface;
            rig.IsTyping = IsTyping;
            // The arrow keys move the camera. Tab still goes from one control to the next.
            root.RegisterCallback<NavigationMoveEvent>(KeepFocus, TrickleDown.TrickleDown);
        }

        public event Action ReconnectRequested;

        public Toasts Toasts { get; }
        public CommandDesk Desk { get; }
        public ControlsPresenter Controls { get; }
        public OverviewPresenter Overview { get; }
        public AssetPanelPresenter Asset { get; }
        public GraphPanelPresenter Graph { get; }
        public ChatPresenter Chat { get; }
        public ActivityPresenter Activity { get; }
        public FloorLabels Labels { get; }
        public SettingsPresenter Settings { get; }
        public VisualElement Root => _root;

        /// <summary>What the banner over the floor says, or null.</summary>
        public string Banner => _banner.IsShown() ? $"{_bannerTitle.text}. {_bannerText.text}" : null;

        public void Dispose()
        {
            _selection.Changed -= OnSelected;
            Asset.Dispose();
            Graph.Dispose();
            Chat.Dispose();
            Controls.Dispose();
            Desk.Dispose();
        }

        // --- Input ----------------------------------------------------------------------------

        bool IsOverInterface(Vector2 screen)
        {
            if (_root.panel == null)
                return false;
            var point = RuntimePanelUtils.ScreenToPanel(
                _root.panel, new Vector2(screen.x, Screen.height - screen.y));
            return !_view.worldBound.Contains(point) || _root.panel.Pick(point) != null;
        }

        bool IsTyping() =>
            Settings.IsOpen || Focused is { } focused
            && (focused is TextField || focused.GetFirstAncestorOfType<TextField>() != null);

        VisualElement Focused => _root.focusController?.focusedElement as VisualElement;

        void KeepFocus(NavigationMoveEvent e)
        {
            if (e.direction is NavigationMoveEvent.Direction.Next
                or NavigationMoveEvent.Direction.Previous || Settings.IsOpen
                || (e.target as VisualElement)?.GetFirstOfType<Slider>() != null)
                return;
            e.StopPropagation();
            _root.focusController.IgnoreEvent(e);
        }

        // --- Tabs -----------------------------------------------------------------------------

        public void OpenTab(int index)
        {
            for (var i = 0; i < _tabs.Length; i++)
            {
                _tabs[i].Tab.EnableInClassList("tab--chosen", i == index);
                _tabs[i].Page.ShowIf(i == index);
            }
            if (index != 1)
                SetGraphSize(false);
        }

        void ToggleGraphSize() => SetGraphSize(!_rightPanel.ClassListContains("right-panel--large"));

        void SetGraphSize(bool large)
        {
            _rightPanel.EnableInClassList("right-panel--large", large);
            _graphSize.text = large ? "Make smaller" : "Enlarge";
        }

        // --- What the application reports -----------------------------------------------------

        public void OnBackendChanged()
        {
            _shown = null;
            _run.text = _seed.text = "none";
            _run.tooltip = "";
            _clock.text = "--:--:--";
            Desk.Restart();
            Controls.OnBackendChanged();
            Overview.Clear();
            Activity.Clear();
            Labels.Clear();
            Chat.Clear();
            Asset.Select(null);
            Graph.Select(null);
        }

        public void OnLayout(Layout layout)
        {
            _shown = null;
            _factoryName.text = layout.Name;
            Overview.OnLayout(layout);
            Activity.OnLayout(layout);
            Labels.OnLayout(layout, _floor);
            Controls.OnLayout();
        }

        public void OnRunStarted(RunInfo run)
        {
            _shown = null;
            _run.text = $"{run.ScenarioTitle} ({run.RunId[..Math.Min(8, run.RunId.Length)]})";
            _run.tooltip = $"{run.RunId}\nstarted {run.StartedAtUtc}\nconfiguration {run.ConfigVersion}";
            _seed.text = run.Seed.ToString(System.Globalization.CultureInfo.InvariantCulture);
            Activity.Clear();
            Chat.ForgetContext();
            Graph.Select(_selection.Selected);
        }

        void OnSelected(string assetId)
        {
            _shown = null;
            Overview.Select(assetId);
            Asset.Select(assetId);
            Graph.Select(assetId);
        }

        // --- Every picture --------------------------------------------------------------------

        /// <param name="moment">Null if there is nothing to show yet.</param>
        public void Render(Moment? moment)
        {
            FitCamera();
            ShowStatus(moment != null);
            Controls.Render(Time.unscaledTime);
            Graph.Render(Time.unscaledTime);
            Toasts.Render();
            if (moment is not { } now)
                return;
            _clock.text = Texts.Clock(now.Time);
            Labels.Place(_rig.Camera, _rig.Distance);
            if (now.From == _shown && now.Live == _shownLive)
                return;
            _shown = now.From;
            _shownLive = now.Live;
            Overview.Show(now.From);
            Asset.Show(now.From, now.Live);
            Activity.Show(now.From, _connection.Store, _selection.Selected);
            Labels.Show(now.From);
        }

        /// <summary>The camera only uses the space between the panels.</summary>
        void FitCamera()
        {
            var all = _root.worldBound;
            var free = _view.worldBound;
            if (!(all.width > 1 && free.width > 1 && free.height > 1))
                return;
            var rect = new Rect(
                free.x / all.width, 1 - free.yMax / all.height,
                free.width / all.width, free.height / all.height);
            if (_rig.Camera.rect != rect)
                _rig.Camera.rect = rect;
        }

        void ShowStatus(bool hasMoment)
        {
            var status = _connection.Store.Status;
            var state = _connection.State;
            _connectionText.text = Texts.Connection(state, status, out var icon) +
                (_connection.Live && status?.State == RuntimeState.Running ? $", {status.Pace:0}×" : "");
            _connectionIcon.Shape = icon;
            var known = _connection.Live;
            _graphLag.text = known ? Texts.GraphLag(status?.Projection) : "unknown";
            _graphLag.tooltip = known ? status?.Projection?.Error ?? "" : "";
            _aiMode.text = known ? Texts.Ai(status?.AiMode) : "unknown";
            Chat.Render(Time.unscaledTime, known ? status?.AiMode : null);
            _dashboard.EnableInClassList("dashboard--stale", hasMoment && !_connection.UpToDate);
            ShowBanner(state, status, hasMoment);
        }

        void ShowBanner(ConnectionState state, RuntimeStatus status, bool hasMoment)
        {
            var frozen = hasMoment
                ? " The picture is frozen and the readings are out of date. The factory may go on."
                : "";
            switch (state)
            {
                case ConnectionState.Closed:
                case ConnectionState.Connecting:
                    Announce(IconShape.Waiting, "Connecting", _session.Address + "." + frozen);
                    return;
                case ConnectionState.Waiting:
                    Announce(IconShape.Warning, "Disconnected",
                        $"{_connection.Problem?.TrimEnd('.')}. Trying again by itself.{frozen}");
                    return;
                case ConnectionState.Incompatible:
                    Announce(IconShape.Critical, "Incompatible backend", _connection.Problem + frozen);
                    return;
            }
            switch (status?.State)
            {
                case RuntimeState.WaitingForStorage:
                    Announce(IconShape.Warning, "The factory waits for its database",
                        "It goes on when the step could be stored. " + status.Problem);
                    return;
                case RuntimeState.Halted:
                    Announce(IconShape.Critical, "The simulation has halted", status.Problem);
                    return;
            }
            if (_connection.LayoutProblem != null)
                Announce(IconShape.Warning, "Can't load the layout", _connection.LayoutProblem);
            else if (!hasMoment)
                Announce(IconShape.Waiting, "Loading the factory", "Waiting for the layout and the first step.");
            else
                _banner.ShowIf(false);
        }

        void Announce(IconShape icon, string title, string text)
        {
            _bannerIcon.Shape = icon;
            _bannerTitle.text = title;
            _bannerText.text = text ?? "";
            _banner.ShowIf(true);
        }
    }
}
