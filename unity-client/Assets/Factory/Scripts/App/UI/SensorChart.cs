using System;
using System.Collections.Generic;
using Factory.Client;
using Factory.Contract;
using UnityEngine;
using UnityEngine.UIElements;

namespace Factory.App
{
    /// <summary>
    /// The last ten simulated minutes of one sensor with its limits, and for a CNC's temperature the
    /// value that the twin expects of a healthy machine.
    /// </summary>
    public sealed class SensorChart : VisualElement
    {
        static readonly Color Measured = new Color32(0x33, 0x8c, 0xed, 255);
        static readonly Color Expected = new Color32(0x00, 0xa8, 0x88, 255);
        static readonly Color Grid = new Color32(0x2c, 0x33, 0x3c, 255);
        static readonly Color Limit = new Color32(0xa3, 0xad, 0xb8, 255);
        static readonly Color Surface = new Color32(0x1b, 0x20, 0x27, 255);
        const int TimeTicks = 5; // every two minutes

        readonly Label _title = new();
        readonly Label _now = new();
        readonly VisualElement _legend = new();
        readonly Label _expectedKey = new();
        readonly VisualElement _plot = new();
        readonly Label _tooltip = new();
        readonly List<Label> _valueTicks = new();
        readonly List<Label> _timeTicks = new();
        readonly LimitLabel _warning = new(IconShape.Warning, "Warning");
        readonly LimitLabel _critical = new(IconShape.Critical, "Critical");

        SensorLayout _sensor;
        SensorHistory _history;
        double _until;
        int _version = -1;
        (double Low, double High, double Step) _scale = (0, 1, 0.5);
        float? _hover;

        sealed class LimitLabel : VisualElement
        {
            readonly Label _text = new();
            readonly string _name;

            public LimitLabel(IconShape icon, string name)
            {
                _name = name;
                AddToClassList("chart-limit");
                pickingMode = PickingMode.Ignore;
                Add(new StatusIcon { Shape = icon });
                Add(_text);
            }

            public void Show(double? limit, string unit)
            {
                EnableInClassList("hidden", limit == null);
                if (limit != null)
                    _text.text = $"{_name} {Texts.Limit(limit.Value)} {unit}";
            }
        }

        public SensorChart()
        {
            AddToClassList("chart");
            var head = new VisualElement();
            head.AddToClassList("chart-head");
            _title.AddToClassList("chart-title");
            _now.AddToClassList("chart-now");
            head.Add(_title);
            head.Add(_now);
            Add(head);

            _legend.AddToClassList("chart-legend");
            _legend.Add(Key("chart-key-measured"));
            _legend.Add(new Label("Measured"));
            _legend.Add(Key("chart-key-expected"));
            _expectedKey.text = "Expected by the twin";
            _legend.Add(_expectedKey);
            Add(_legend);

            _plot.AddToClassList("chart-plot");
            _plot.generateVisualContent += Draw;
            _plot.RegisterCallback<PointerMoveEvent>(e => Hover(e.localPosition.x));
            _plot.RegisterCallback<PointerLeaveEvent>(_ => Hover(null));
            _plot.RegisterCallback<GeometryChangedEvent>(_ => PlaceLabels());
            Add(_plot);
            for (var i = 0; i <= TimeTicks; i++)
                _timeTicks.Add(Tick("chart-time-tick"));
            _plot.Add(_warning);
            _plot.Add(_critical);
            _tooltip.AddToClassList("chart-tooltip");
            _tooltip.AddToClassList("hidden");
            _tooltip.pickingMode = PickingMode.Ignore;
            _plot.Add(_tooltip);
        }

        public string SensorId => _sensor?.SensorId;
        public string NowText => _now.text;
        public bool ShowsExpected => !_legend.ClassListContains("hidden");
        public string TooltipText => _tooltip.text;

        static VisualElement Key(string style)
        {
            var key = new VisualElement();
            key.AddToClassList("chart-key");
            key.AddToClassList(style);
            return key;
        }

        Label Tick(string style)
        {
            var label = new Label { pickingMode = PickingMode.Ignore };
            label.AddToClassList("chart-tick");
            label.AddToClassList(style);
            _plot.Add(label);
            return label;
        }

        public void Show(SensorLayout sensor, SensorHistory history)
        {
            _sensor = sensor;
            _history = history;
            _version = -1;
            _hover = null;
            _title.text = $"{Texts.KindOf(sensor.Kind)} ({sensor.Unit})";
            tooltip = sensor.SensorId;
            _warning.Show(sensor.WarningLimit, sensor.Unit);
            _critical.Show(sensor.CriticalLimit, sensor.Unit);
            _legend.AddToClassList("hidden");
        }

        /// <param name="reading">The reading of the step that is shown.</param>
        /// <param name="until">Nothing later than this simulated time is drawn.</param>
        /// <param name="live">False if the connection is lost, so the reading is an old one.</param>
        public void Refresh(Sensor reading, double until, bool live)
        {
            _now.text = Texts.Reading(reading) + (live ? "" : " (out of date)");
            _now.EnableInClassList("chart-now-bad", !live || reading?.Quality != Quality.Good);
            if (_history.Version == _version && until == _until)
                return;
            _version = _history.Version;
            _until = until;
            _scale = ScaleFor(_history.Points, _sensor);
            _legend.EnableInClassList("hidden", !HasExpected());
            PlaceLabels();
            _plot.MarkDirtyRepaint();
            Hover(_hover);
        }

        bool HasExpected()
        {
            foreach (var point in _history.Points)
                if (point.Expected != null)
                    return true;
            return false;
        }

        /// <summary>A range with round numbers that has every point and every limit in it.</summary>
        public static (double Low, double High, double Step) ScaleFor(
            IReadOnlyList<ReadingPoint> points, SensorLayout sensor)
        {
            var low = double.MaxValue;
            var high = double.MinValue;
            void Include(double? value)
            {
                if (value == null)
                    return;
                low = Math.Min(low, value.Value);
                high = Math.Max(high, value.Value);
            }
            foreach (var point in points)
            {
                Include(point.Value);
                Include(point.Expected);
            }
            Include(sensor.WarningLimit);
            Include(sensor.CriticalLimit);
            if (sensor.Kind != SensorKind.Temperature)
                Include(0);
            if (low > high)
                (low, high) = (0, 1);
            var rough = Math.Max((high - low) / 4, 1e-3);
            var magnitude = Math.Pow(10, Math.Floor(Math.Log10(rough)));
            var step = magnitude * (rough / magnitude) switch
            {
                <= 1 => 1,
                <= 2 => 2,
                <= 5 => 5,
                _ => 10,
            };
            low = Math.Floor(low / step) * step;
            high = Math.Ceiling(high / step + 0.1) * step; // some air above the highest value
            return (low, high, step);
        }

        double From => Math.Max(0, _until - SensorHistory.WindowS);
        double Span => SensorHistory.WindowS;

        float X(double time) => (float)((time - From) / Span) * _plot.contentRect.width;

        float Y(double value) =>
            (float)(1 - (value - _scale.Low) / (_scale.High - _scale.Low)) * _plot.contentRect.height;

        void PlaceLabels()
        {
            if (_sensor == null || _plot.contentRect.height < 1)
                return;
            var count = (int)Math.Round((_scale.High - _scale.Low) / _scale.Step) + 1;
            while (_valueTicks.Count < count)
                _valueTicks.Add(Tick("chart-value-tick"));
            for (var i = 0; i < _valueTicks.Count; i++)
            {
                _valueTicks[i].EnableInClassList("hidden", i >= count);
                if (i >= count)
                    continue;
                var value = _scale.Low + i * _scale.Step;
                _valueTicks[i].text = value.ToString(
                    _scale.Step < 0.1 ? "0.00" : _scale.Step < 1 ? "0.0" : "0",
                    System.Globalization.CultureInfo.InvariantCulture);
                _valueTicks[i].style.top = Y(value);
            }
            for (var i = 0; i < _timeTicks.Count; i++)
            {
                var time = TickTime(i);
                _timeTicks[i].EnableInClassList("hidden", time > From + Span);
                _timeTicks[i].text = $"{time / 60:0} min";
                _timeTicks[i].style.left = X(time);
            }
            _warning.style.top = Y(_sensor.WarningLimit ?? 0);
            _critical.style.top = Y(_sensor.CriticalLimit ?? 0);
        }

        double TickTime(int index)
        {
            var step = Span / TimeTicks;
            return (Math.Ceiling(From / step) + index) * step;
        }

        void Draw(MeshGenerationContext context)
        {
            if (_history == null || _plot.contentRect.width < 1 || _plot.contentRect.height < 1)
                return;
            var painter = context.painter2D;
            for (var value = _scale.Low; value <= _scale.High + _scale.Step / 2; value += _scale.Step)
                Horizontal(painter, value, Grid, 1);
            foreach (var limit in new[] { _sensor.WarningLimit, _sensor.CriticalLimit })
                if (limit != null)
                {
                    painter.SetDashPattern(new[] { 6f, 4f });
                    Horizontal(painter, limit.Value, Limit, 1.5f);
                    painter.SetDashPattern(Array.Empty<float>());
                }
            Curve(painter, p => p.Expected, Expected);
            Curve(painter, p => p.Value, Measured);
            if (_hover == null || Nearest(_hover.Value) is not { } nearest)
                return;
            Vertical(painter, nearest.Time);
            Marker(painter, nearest.Time, nearest.Expected, Expected);
            Marker(painter, nearest.Time, nearest.Value, Measured);
        }

        void Horizontal(Painter2D painter, double value, Color colour, float width)
        {
            painter.strokeColor = colour;
            painter.lineWidth = width;
            painter.BeginPath();
            painter.MoveTo(new Vector2(0, Y(value)));
            painter.LineTo(new Vector2(_plot.contentRect.width, Y(value)));
            painter.Stroke();
        }

        void Vertical(Painter2D painter, double time)
        {
            painter.strokeColor = Limit;
            painter.lineWidth = 1;
            painter.BeginPath();
            painter.MoveTo(new Vector2(X(time), 0));
            painter.LineTo(new Vector2(X(time), _plot.contentRect.height));
            painter.Stroke();
        }

        void Marker(Painter2D painter, double time, double? value, Color colour)
        {
            if (value == null)
                return;
            foreach (var (radius, fill) in new[] { (6f, Surface), (4f, colour) })
            {
                painter.fillColor = fill;
                painter.BeginPath();
                painter.Arc(new Vector2(X(time), Y(value.Value)), radius,
                    Angle.Degrees(0), Angle.Degrees(360));
                painter.Fill();
            }
        }

        void Curve(Painter2D painter, Func<ReadingPoint, double?> value, Color colour)
        {
            painter.strokeColor = colour;
            painter.lineWidth = 2;
            painter.lineJoin = LineJoin.Round;
            painter.lineCap = LineCap.Round;
            painter.BeginPath();
            var drawing = false;
            foreach (var point in _history.Points)
            {
                if (point.Time < From)
                    continue;
                if (point.Time > _until)
                    break;
                if (value(point) is not { } y)
                {
                    drawing = false; // a gap in the data is a gap in the line
                    continue;
                }
                var position = new Vector2(X(point.Time), Y(y));
                if (drawing)
                    painter.LineTo(position);
                else
                    painter.MoveTo(position);
                drawing = true;
            }
            painter.Stroke();
        }

        ReadingPoint? Nearest(float x)
        {
            ReadingPoint? nearest = null;
            foreach (var point in _history.Points)
                if (point.Time >= From && point.Time <= _until
                    && (nearest == null || Math.Abs(X(point.Time) - x)
                        < Math.Abs(X(nearest.Value.Time) - x)))
                    nearest = point;
            return nearest;
        }

        internal void Hover(float? x)
        {
            _hover = x;
            var point = x == null || _history == null ? null : Nearest(x.Value);
            _tooltip.EnableInClassList("hidden", point == null);
            if (point is { } p)
            {
                var decimals = Texts.Decimals(_sensor.Kind);
                _tooltip.text = $"{Texts.Clock(p.Time)}\nMeasured " +
                    (p.Value == null ? "no signal"
                        : $"{Texts.Number(p.Value.Value, decimals)} {_sensor.Unit}") +
                    (p.Expected == null ? ""
                        : $"\nExpected {Texts.Number(p.Expected.Value, decimals)} {_sensor.Unit}");
                var right = X(p.Time) > _plot.contentRect.width / 2;
                _tooltip.style.left = right ? StyleKeyword.Auto : X(p.Time) + 10;
                _tooltip.style.right = right
                    ? _plot.contentRect.width - X(p.Time) + 10
                    : StyleKeyword.Auto;
            }
            _plot.MarkDirtyRepaint();
        }
    }
}
