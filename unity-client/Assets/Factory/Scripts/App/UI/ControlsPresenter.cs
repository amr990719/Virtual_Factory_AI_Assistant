using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Threading;
using Factory.Client;
using Factory.Contract;
using UnityEngine.UIElements;

namespace Factory.App
{
    /// <summary>Runs, pausing, pace and faults. The backend checks everything again.</summary>
    public sealed class ControlsPresenter : IDisposable
    {
        const long LargestSeed = (1L << 53) - 1;
        const float RetryS = 3;
        static readonly double[] Paces = { 1, 5, 10 };

        /// <summary>What each failure mode can hit.</summary>
        static readonly (string Mode, string Name, AssetType Type)[] Faults =
        {
            ("COOLING_FAILURE", "Cooling failure", AssetType.Cnc),
            ("COOLING_DEGRADED", "Degraded cooling", AssetType.Cnc),
            ("BEARING_WEAR", "Bearing wear", AssetType.Cnc),
            ("CONVEYOR_JAM", "Conveyor jam", AssetType.Conveyor),
            ("SENSOR_DROPOUT", "Sensor dropout", AssetType.Unknown), // any sensor
        };

        readonly FactoryConnection _connection;
        readonly CommandDesk _desk;
        readonly Button _pause;
        readonly Button _step;
        readonly Button _start;
        readonly Button _fault;
        readonly Button[] _paces;
        readonly DropdownField _scenario;
        readonly Label _scenarioText;
        readonly TextField _seed;
        readonly DropdownField _faultMode;
        readonly DropdownField _faultTarget;
        readonly Toasts _toasts;

        CancellationTokenSource _stop = new();
        IReadOnlyList<ScenarioInfo> _scenarios;
        bool _loading;
        float _nextLoad;

        public ControlsPresenter(
            VisualElement root, FactoryConnection connection, CommandDesk desk, Toasts toasts)
        {
            _connection = connection;
            _desk = desk;
            _toasts = toasts;
            _pause = root.Need<Button>("pauseButton");
            _step = root.Need<Button>("stepButton");
            _start = root.Need<Button>("startButton");
            _fault = root.Need<Button>("faultButton");
            _scenario = root.Need<DropdownField>("scenarioField");
            _scenarioText = root.Need<Label>("scenarioText");
            _seed = root.Need<TextField>("seedField");
            _faultMode = root.Need<DropdownField>("faultField");
            _faultTarget = root.Need<DropdownField>("faultTargetField");

            _pause.clicked += TogglePause;
            _step.clicked += () => _desk.Do(null, (api, cancel) => api.StepAsync(cancel));
            _start.clicked += StartRun;
            _fault.clicked += Inject;
            _scenario.RegisterValueChangedCallback(_ => ShowScenario());
            _faultMode.choices = Faults.Select(f => f.Name).ToList();
            _faultMode.RegisterValueChangedCallback(_ => ShowTargets());

            var paces = root.Need<VisualElement>("paceButtons");
            _paces = Paces.Select(pace =>
            {
                var button = new Button { text = $"{pace:0}×", tooltip = $"{pace:0} simulated seconds per second" };
                button.AddToClassList("button");
                button.AddToClassList("grow");
                button.clicked += () =>
                    _desk.Do(null, (api, cancel) => api.SetPaceAsync(pace, cancel));
                paces.Add(button);
                return button;
            }).ToArray();
            Enable(false);
        }

        public void Dispose() => _stop.Cancel();

        bool IsPaused => _connection.Store.Status?.State == RuntimeState.Paused;

        public void OnBackendChanged()
        {
            _stop.Cancel();
            _stop = new CancellationTokenSource();
            _scenarios = null;
            _loading = false;
            _nextLoad = 0;
            _scenario.choices = new List<string>();
            _scenario.SetValueWithoutNotify("");
            _scenarioText.text = "";
            Enable(false);
        }

        public void OnLayout()
        {
            _faultMode.index = Math.Max(0, _faultMode.index);
            ShowTargets();
        }

        /// <param name="now">Wall-clock seconds.</param>
        public void Render(float now)
        {
            var status = _connection.Store.Status;
            var live = _connection.Live && status != null;
            if (live && _scenarios == null && !_loading && now >= _nextLoad)
                LoadScenarios(now);
            Enable(live);
            if (!live)
                return;
            _pause.text = IsPaused ? "Resume" : "Pause";
            _step.SetEnabled(IsPaused);
            for (var i = 0; i < Paces.Length; i++)
                _paces[i].EnableInClassList("button-chosen", Math.Abs(status.Pace - Paces[i]) < 0.01);
        }

        void Enable(bool live)
        {
            _pause.SetEnabled(live);
            _step.SetEnabled(live);
            _start.SetEnabled(live && _scenarios != null);
            _fault.SetEnabled(live && _connection.UpToDate && _connection.Layout != null);
            foreach (var button in _paces)
                button.SetEnabled(live);
        }

        async void LoadScenarios(float now)
        {
            var cancel = _stop.Token;
            _loading = true;
            _nextLoad = now + RetryS;
            try
            {
                var scenarios = await _connection.Api.GetScenariosAsync(cancel);
                if (cancel.IsCancellationRequested)
                    return;
                _scenarios = scenarios;
                _scenario.choices = scenarios.Select(s => s.Title).ToList();
                _scenario.index = 0;
                ShowScenario();
            }
            catch (OperationCanceledException)
            {
            }
            catch (ApiException error)
            {
                if (!cancel.IsCancellationRequested)
                    _scenarioText.text = "Can't load the scenarios: " + error.Message;
            }
            finally
            {
                if (!cancel.IsCancellationRequested)
                    _loading = false;
            }
        }

        ScenarioInfo Chosen =>
            _scenarios != null && _scenario.index >= 0 && _scenario.index < _scenarios.Count
                ? _scenarios[_scenario.index]
                : null;

        void ShowScenario()
        {
            if (Chosen is not { } scenario)
                return;
            _scenarioText.text = scenario.Description;
            _seed.value = scenario.Seed.ToString(CultureInfo.InvariantCulture);
        }

        void TogglePause()
        {
            if (IsPaused)
                _desk.Do(null, (api, cancel) => api.ResumeAsync(cancel));
            else
                _desk.Do(null, (api, cancel) => api.PauseAsync(cancel));
        }

        void StartRun()
        {
            if (Chosen is not { } scenario)
                return;
            if (!TryReadSeed(_seed.value, out var seed))
            {
                _toasts.Show(IconShape.Warning, "The seed has to be a whole number from 0 to 2^53 - 1");
                return;
            }
            var request = new StartRunRequest { ScenarioId = scenario.ScenarioId, Seed = seed };
            _desk.Do($"Started {scenario.Title} with seed {seed}",
                (api, cancel) => api.StartRunAsync(request, cancel));
        }

        internal static bool TryReadSeed(string text, out long seed) =>
            long.TryParse(text, NumberStyles.None, CultureInfo.InvariantCulture, out seed)
            && seed <= LargestSeed;

        void ShowTargets()
        {
            if (_connection.Layout is not { } layout || _faultMode.index < 0)
                return;
            var type = Faults[_faultMode.index].Type;
            _faultTarget.choices = type == AssetType.Unknown
                ? layout.Sensors.Select(s => s.SensorId).ToList()
                : layout.Machines.Where(m => m.Type == type).Select(m => m.AssetId).ToList();
            _faultTarget.index = 0;
        }

        void Inject()
        {
            if (_faultMode.index < 0 || string.IsNullOrEmpty(_faultTarget.value))
                return;
            var fault = Faults[_faultMode.index];
            var sensor = fault.Type == AssetType.Unknown
                ? _connection.Layout.Sensors.First(s => s.SensorId == _faultTarget.value)
                : null;
            var request = new FaultRequest
            {
                FailureMode = fault.Mode,
                AssetId = sensor?.AssetId ?? _faultTarget.value,
                SensorId = sensor?.SensorId,
                RunId = _connection.Store.Latest?.RunId,
            };
            _desk.Send($"{fault.Name} at {_faultTarget.value}",
                (api, cancel) => api.InjectFaultAsync(request, cancel));
        }
    }
}
