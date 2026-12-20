using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using Factory.Client;
using Factory.Contract;
using UnityEngine.UIElements;

namespace Factory.App
{
    /// <summary>Everything about the selected asset: badges, charts, tags, interlocks, commands.</summary>
    public sealed class AssetPanelPresenter : IDisposable
    {
        const int MaxPoints = 2000; // more than the window has, so the backend never averages
        static readonly TimeSpan Retry = TimeSpan.FromSeconds(3);

        readonly FactoryConnection _connection;
        readonly CommandDesk _desk;
        readonly VisualElement _empty;
        readonly VisualElement _details;
        readonly Label _name;
        readonly StatusIcon _stateIcon;
        readonly Label _stateText;
        readonly StatusIcon _healthIcon;
        readonly Label _healthText;
        readonly VisualElement _derated;
        readonly VisualElement _twinStop;
        readonly Label _note;
        readonly VisualElement _chartBox;
        readonly VisualElement _factBox;
        readonly VisualElement _restart;
        readonly VisualElement _checks;
        readonly VisualElement _coolantRow;
        readonly VisualElement[] _commands;
        readonly Slider _speed;
        readonly Slider _coolant;

        readonly List<SensorChart> _charts = new();
        readonly List<SensorHistory> _histories = new();
        readonly Dictionary<string, Label> _facts = new();
        CancellationTokenSource _stop = new();
        MachineLayout _asset;
        string _runId;

        public AssetPanelPresenter(VisualElement root, FactoryConnection connection, CommandDesk desk)
        {
            _connection = connection;
            _desk = desk;
            _empty = root.Need<VisualElement>("assetEmpty");
            _details = root.Need<VisualElement>("assetDetails");
            _name = root.Need<Label>("assetName");
            _stateIcon = root.Need<StatusIcon>("stateIcon");
            _stateText = root.Need<Label>("stateText");
            _healthIcon = root.Need<StatusIcon>("healthIcon");
            _healthText = root.Need<Label>("healthText");
            _derated = root.Need<VisualElement>("deratedBadge");
            _twinStop = root.Need<VisualElement>("twinStopBadge");
            _note = root.Need<Label>("historyNote");
            _chartBox = root.Need<VisualElement>("charts");
            _factBox = root.Need<VisualElement>("assetFacts");
            _restart = root.Need<VisualElement>("restartSection");
            _checks = root.Need<VisualElement>("restartChecks");
            _coolantRow = root.Need<VisualElement>("coolantRow");
            _speed = root.Need<Slider>("speedSlider");
            _coolant = root.Need<Slider>("coolantSlider");

            root.Need<Button>("focusButton").clicked += () => FocusRequested?.Invoke(_asset?.AssetId);
            var stop = root.Need<Button>("assetStopButton");
            var start = root.Need<Button>("assetStartButton");
            var speed = root.Need<Button>("speedButton");
            var coolant = root.Need<Button>("coolantButton");
            stop.clicked += () => Send("Stop", "StopAsset");
            start.clicked += () => Send("Start", "StartAsset");
            speed.clicked += () => Send(
                $"Speed {Texts.Percent(_speed.value)}", "SetSpeed", speed: Round(_speed.value));
            coolant.clicked += () => Send(
                $"Coolant {Texts.Percent(_coolant.value)}", "SetCoolantBoost",
                boost: Round(_coolant.value));
            _commands = new VisualElement[] { stop, start, speed, coolant };

            _connection.StepArrived += OnStep;
            _connection.SnapshotArrived += OnSnapshot;
        }

        public event Action<string> FocusRequested;

        public IReadOnlyList<SensorChart> Charts => _charts;
        public string AssetId => _asset?.AssetId;
        public string HealthText => _healthText.text;
        public string Fact(string name) => _facts.TryGetValue(name, out var fact) ? fact.text : null;

        static double Round(float value) => Math.Round(value, 2);

        public void Dispose()
        {
            _stop.Cancel();
            _connection.StepArrived -= OnStep;
            _connection.SnapshotArrived -= OnSnapshot;
        }

        public void Select(string assetId)
        {
            _asset = assetId == null
                ? null
                : _connection.Layout?.Machines.FirstOrDefault(m => m.AssetId == assetId);
            _empty.ShowIf(_asset == null);
            _details.ShowIf(_asset != null);
            _charts.Clear();
            _histories.Clear();
            _chartBox.Clear();
            _factBox.Clear();
            _facts.Clear();
            _checks.Clear();
            _stop.Cancel();
            if (_asset == null)
                return;

            _name.text = _asset.AssetId;
            foreach (var sensor in _connection.Layout.Sensors.Where(s => s.AssetId == assetId))
            {
                var chart = new SensorChart();
                var history = new SensorHistory(sensor.SensorId);
                chart.Show(sensor, history);
                _charts.Add(chart);
                _histories.Add(history);
                _chartBox.Add(chart);
            }
            var isCnc = _asset.Type == AssetType.Cnc;
            _coolantRow.ShowIf(isCnc);
            var facts = new List<string> { "Speed, set", "Speed, actual" };
            if (_asset.Type != AssetType.Conveyor)
                facts.AddRange(new[] { "Phase", "Part" });
            if (isCnc)
                facts.Add("Coolant flow");
            facts.AddRange(new[] { "Load", "Power", "Completed", "Downtime", "Energy", "Episode" });
            foreach (var name in facts)
            {
                var value = Elements.Text("asset-fact-value", "-");
                _factBox.Add(Elements.Box(
                    "asset-fact", Elements.Text("asset-fact-name", name), value));
                _facts[name] = value;
            }
            if (_connection.Store.Latest is not { } latest)
                return;
            if (latest.Machine(assetId) is { } machine)
            {
                _speed.value = (float)machine.SpeedSetpointRatio;
                _coolant.value = (float)(machine.CoolantBoost ?? 1);
            }
            Load(latest);
        }

        void OnStep(Frame frame)
        {
            foreach (var history in _histories)
                history.Add(frame);
        }

        void OnSnapshot(Frame frame)
        {
            if (_asset == null)
                return;
            if (frame.RunId != _runId)
                Select(_asset.AssetId); // another run has other readings
            else
                Load(frame);
        }

        async void Load(Frame frame)
        {
            _runId = frame.RunId;
            OnStep(frame);
            _stop.Cancel();
            _stop = new CancellationTokenSource();
            var cancel = _stop.Token;
            var from = Math.Max(0, frame.Time - SensorHistory.WindowS);
            Note("Loading the earlier readings");
            var missing = new Queue<SensorHistory>(_histories);
            try
            {
                while (missing.Count > 0)
                {
                    try
                    {
                        var stored = await _connection.Api.GetReadingsAsync(
                            frame.RunId, missing.Peek().SensorId, from, MaxPoints, cancel);
                        if (cancel.IsCancellationRequested)
                            return;
                        missing.Dequeue().Load(stored);
                    }
                    catch (ApiException error) when (!cancel.IsCancellationRequested)
                    {
                        Note("Earlier readings are missing: " + error.Message);
                        await Task.Delay(Retry, cancel);
                    }
                }
                Note(null);
            }
            catch (Exception) when (cancel.IsCancellationRequested)
            {
                // Something else is shown now.
            }
        }

        void Note(string text)
        {
            _note.ShowIf(text != null);
            _note.text = text ?? "";
        }

        public void Show(Frame frame, bool live)
        {
            foreach (var command in _commands)
                command.SetEnabled(live);
            if (_asset == null || frame.Machine(_asset.AssetId) is not { } machine)
                return;
            _stateIcon.Shape = StatusIcon.For(machine.OperatingState);
            _stateText.text = Texts.State(machine.OperatingState);
            _healthIcon.Shape = StatusIcon.For(machine.Health);
            _healthText.text = Texts.HealthOf(machine, frame.Snapshot);
            _derated.ShowIf(machine.Derated);
            _twinStop.ShowIf(machine.StoppedByTwin);
            foreach (var chart in _charts)
                chart.Refresh(frame.Sensor(chart.SensorId), frame.Time, live);
            ShowFacts(machine);
            ShowChecks(machine.FailedRestartChecks ?? Array.Empty<string>());
        }

        void ShowFacts(Machine machine)
        {
            Set("Speed, set", Texts.Percent(machine.SpeedSetpointRatio));
            Set("Speed, actual", machine.SpeedActualRatio is { } actual ? Texts.Percent(actual) : "-");
            Set("Phase", machine.Phase == null
                ? "none"
                : $"{Texts.Sentence(machine.Phase)} {Texts.Percent(machine.PhaseProgress ?? 0)}");
            Set("Part", machine.PartId ?? "none");
            Set("Coolant flow", Texts.Percent(machine.CoolantBoost ?? 1));
            Set("Load", Texts.Percent(machine.Load));
            Set("Power", $"{Texts.Number(machine.PowerW / 1000, 2)} kW");
            Set("Completed", $"{machine.PartsCompleted} parts");
            Set("Downtime", Texts.Duration(machine.DowntimeS));
            Set("Energy", $"{Texts.Number(machine.EnergyKwh, 2)} kWh");
            Set("Episode", machine.EpisodeId ?? "none");
        }

        void Set(string name, string text)
        {
            if (_facts.TryGetValue(name, out var label))
                label.text = text;
        }

        void ShowChecks(IReadOnlyList<string> failed)
        {
            _restart.ShowIf(failed.Count > 0);
            while (_checks.childCount < failed.Count)
                _checks.Add(Elements.Box(
                    "check", new StatusIcon { Shape = IconShape.Waiting }, new Label()));
            for (var i = 0; i < _checks.childCount; i++)
            {
                _checks[i].ShowIf(i < failed.Count);
                if (i < failed.Count)
                    _checks[i].Q<Label>().text = Texts.RestartCheck(failed[i]);
            }
        }

        void Send(string what, string action, double? speed = null, double? boost = null)
        {
            if (_asset == null)
                return;
            var request = new CommandRequest
            {
                Action = action,
                AssetId = _asset.AssetId,
                SpeedRatio = speed,
                Boost = boost,
                RunId = _connection.Store.Latest?.RunId,
            };
            _desk.Send($"{_asset.AssetId}: {what}",
                (api, cancel) => api.SendCommandAsync(request, cancel));
        }
    }
}
