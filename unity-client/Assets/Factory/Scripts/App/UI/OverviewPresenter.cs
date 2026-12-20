using System;
using System.Collections.Generic;
using Factory.Client;
using Factory.Contract;
using UnityEngine.UIElements;

namespace Factory.App
{
    /// <summary>The production figures and the list of assets.</summary>
    public sealed class OverviewPresenter
    {
        sealed class Row
        {
            public string AssetId;
            public Button Button;
            public StatusIcon StateIcon;
            public Label State;
            public StatusIcon HealthIcon;
            public Label Health;
        }

        readonly VisualElement _list;
        readonly Dictionary<string, Label> _figures = new();
        readonly List<Row> _rows = new();

        public OverviewPresenter(VisualElement root)
        {
            _list = root.Need<VisualElement>("assetList");
            var figures = root.Need<VisualElement>("figures");
            foreach (var name in new[]
                     {
                         "Throughput (parts/h)", "Work in progress", "Finished parts", "Scrapped parts",
                         "Downtime, all machines", "Energy (kWh)",
                     })
            {
                var value = Elements.Text("figure-value", "-");
                figures.Add(Elements.Box("figure", value, Elements.Text("figure-name", name)));
                _figures[name] = value;
            }
        }

        public event Action<string> AssetChosen;

        public string Figure(string name) => _figures[name].text;

        public void OnLayout(Layout layout)
        {
            _list.Clear();
            _rows.Clear();
            foreach (var machine in layout.Machines)
            {
                var row = new Row
                {
                    AssetId = machine.AssetId,
                    Button = new Button(),
                    StateIcon = new StatusIcon(),
                    State = Elements.Text("asset-row-state"),
                    HealthIcon = new StatusIcon(),
                    Health = Elements.Text("asset-row-health"),
                };
                row.Button.name = "asset-" + machine.AssetId;
                row.Button.AddToClassList("asset-row");
                row.Button.Add(Elements.Text("asset-row-name", machine.AssetId));
                row.Button.Add(row.StateIcon);
                row.Button.Add(row.State);
                row.Button.Add(row.HealthIcon);
                row.Button.Add(row.Health);
                row.Button.clicked += () => AssetChosen?.Invoke(row.AssetId);
                _list.Add(row.Button);
                _rows.Add(row);
            }
        }

        public void Select(string assetId)
        {
            foreach (var row in _rows)
                row.Button.EnableInClassList("asset-row--selected", row.AssetId == assetId);
        }

        public void Clear()
        {
            foreach (var value in _figures.Values)
                value.text = "-";
            _list.Clear();
            _rows.Clear();
        }

        public void Show(Frame frame)
        {
            var production = frame.Snapshot.Production;
            var downtime = 0.0;
            foreach (var machine in frame.Snapshot.Machines)
                downtime += machine.DowntimeS;
            _figures["Throughput (parts/h)"].text = Texts.Number(production.ThroughputPerHour, 0);
            _figures["Work in progress"].text = Texts.Number(production.WorkInProgress, 0);
            _figures["Finished parts"].text = Texts.Number(production.PartsFinished, 0);
            _figures["Scrapped parts"].text = Texts.Number(production.PartsScrapped, 0);
            _figures["Downtime, all machines"].text = Texts.Duration(downtime);
            _figures["Energy (kWh)"].text = Texts.Number(production.EnergyKwh, 2);

            foreach (var row in _rows)
            {
                if (frame.Machine(row.AssetId) is not { } machine)
                    continue;
                row.StateIcon.Shape = StatusIcon.For(machine.OperatingState);
                row.State.text = Texts.State(machine.OperatingState);
                row.HealthIcon.Shape = StatusIcon.For(machine.Health);
                row.Health.text = machine.Health.ToString();
                row.Button.tooltip = Texts.HealthOf(machine, frame.Snapshot);
            }
        }
    }
}
