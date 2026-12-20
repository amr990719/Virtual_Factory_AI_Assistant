using Factory.Contract;
using UnityEngine;
using UnityEngine.UIElements;

namespace Factory.App
{
    /// <summary>Each meaning has its own shape, so colour is never the only difference.</summary>
    public enum IconShape
    {
        None,
        Good, // circle with a tick
        Twin, // diamond with an eye: inferred, not measured
        Warning, // triangle with an exclamation mark
        Critical, // octagon with a cross
        Unknown, // dashed circle with a question mark
        Running, // play
        Paused, // two bars
        Stopped, // square
        Waiting, // hourglass
        Wrench,
    }

    /// <summary>A drawn icon. The default font has no symbols that could do this.</summary>
    [UxmlElement]
    public sealed partial class StatusIcon : VisualElement
    {
        public static readonly Color Good = Hex(0x0aac23);
        public static readonly Color Twin = Hex(0x9887ef);
        public static readonly Color Warning = Hex(0xfbb315);
        public static readonly Color Critical = Hex(0xdc3c3d);
        public static readonly Color Neutral = Hex(0xa3adb8);
        public static readonly Color Maintenance = Hex(0x338ced);

        IconShape _shape;

        public StatusIcon()
        {
            AddToClassList("icon");
            pickingMode = PickingMode.Ignore;
            generateVisualContent += Draw;
        }

        [UxmlAttribute]
        public IconShape Shape
        {
            get => _shape;
            set
            {
                if (_shape == value)
                    return;
                _shape = value;
                MarkDirtyRepaint();
            }
        }

        static Color Hex(int rgb) => new Color32(
            (byte)(rgb >> 16), (byte)(rgb >> 8 & 255), (byte)(rgb & 255), 255);

        public static IconShape For(Health health) => health switch
        {
            Health.Normal => IconShape.Good,
            Health.Advisory => IconShape.Twin,
            Health.Warning => IconShape.Warning,
            Health.Critical => IconShape.Critical,
            _ => IconShape.Unknown,
        };

        public static IconShape For(OperatingState state) => state switch
        {
            OperatingState.Running => IconShape.Running,
            OperatingState.Stopped => IconShape.Stopped,
            OperatingState.Maintenance => IconShape.Wrench,
            OperatingState.Unknown => IconShape.Unknown,
            _ => IconShape.Waiting,
        };

        public static IconShape For(Severity severity) => severity switch
        {
            Severity.Advisory => IconShape.Twin,
            Severity.Warning => IconShape.Warning,
            Severity.Critical => IconShape.Critical,
            _ => IconShape.Unknown,
        };

        public static Color ColourOf(IconShape shape) => shape switch
        {
            IconShape.Good or IconShape.Running => Good,
            IconShape.Twin => Twin,
            IconShape.Warning => Warning,
            IconShape.Critical => Critical,
            IconShape.Wrench => Maintenance,
            _ => Neutral,
        };

        void Draw(MeshGenerationContext context)
        {
            var size = Mathf.Min(contentRect.width, contentRect.height);
            if (_shape == IconShape.None || size < 1)
                return;
            var colour = ColourOf(_shape);
            var sign = new Color(0.07f, 0.09f, 0.11f);
            var pen = new Pen(context.painter2D, contentRect.center, size / 2);
            switch (_shape)
            {
                case IconShape.Good:
                    pen.Circle(0.95f, colour);
                    pen.Line(sign, 0.22f, (-0.42f, 0.02f), (-0.1f, 0.36f), (0.46f, -0.34f));
                    break;
                case IconShape.Twin:
                    pen.Fill(colour, (0, -1), (1, 0), (0, 1), (-1, 0));
                    pen.Circle(0.26f, sign);
                    break;
                case IconShape.Warning:
                    pen.Fill(colour, (0, -0.95f), (1, 0.85f), (-1, 0.85f));
                    pen.Line(sign, 0.2f, (0, -0.35f), (0, 0.25f));
                    pen.Line(sign, 0.2f, (0, 0.5f), (0, 0.62f));
                    break;
                case IconShape.Critical:
                    const float c = 0.41f;
                    pen.Fill(colour, (-c, -1), (c, -1), (1, -c), (1, c), (c, 1), (-c, 1), (-1, c),
                        (-1, -c));
                    pen.Line(Color.white, 0.22f, (-0.4f, -0.4f), (0.4f, 0.4f));
                    pen.Line(Color.white, 0.22f, (-0.4f, 0.4f), (0.4f, -0.4f));
                    break;
                case IconShape.Unknown:
                    pen.Ring(0.85f, colour, 0.18f);
                    pen.Line(colour, 0.2f, (-0.28f, -0.22f), (-0.1f, -0.45f), (0.2f, -0.42f),
                        (0.26f, -0.14f), (0, 0.08f), (0, 0.2f));
                    pen.Line(colour, 0.2f, (0, 0.45f), (0, 0.55f));
                    break;
                case IconShape.Running:
                    pen.Fill(colour, (-0.6f, -0.85f), (0.9f, 0), (-0.6f, 0.85f));
                    break;
                case IconShape.Paused:
                    pen.Line(colour, 0.36f, (-0.4f, -0.75f), (-0.4f, 0.75f));
                    pen.Line(colour, 0.36f, (0.4f, -0.75f), (0.4f, 0.75f));
                    break;
                case IconShape.Stopped:
                    pen.Fill(colour, (-0.7f, -0.7f), (0.7f, -0.7f), (0.7f, 0.7f), (-0.7f, 0.7f));
                    break;
                case IconShape.Waiting:
                    pen.Fill(colour, (-0.65f, -0.85f), (0.65f, -0.85f), (0, 0));
                    pen.Fill(colour, (-0.65f, 0.85f), (0.65f, 0.85f), (0, 0));
                    break;
                case IconShape.Wrench:
                    pen.Line(colour, 0.36f, (-0.7f, 0.7f), (0.25f, -0.25f));
                    pen.Line(colour, 0.32f, (0.15f, -0.9f), (0.1f, -0.2f), (0.2f, -0.1f),
                        (0.9f, -0.15f));
                    break;
            }
        }

        /// <summary>Draws in units of half the icon's size, around its centre.</summary>
        readonly struct Pen
        {
            readonly Painter2D _painter;
            readonly Vector2 _centre;
            readonly float _unit;

            public Pen(Painter2D painter, Vector2 centre, float unit)
            {
                _painter = painter;
                _centre = centre;
                _unit = unit;
            }

            void Trace((float X, float Y)[] points)
            {
                _painter.BeginPath();
                for (var i = 0; i < points.Length; i++)
                {
                    var point = _centre + new Vector2(points[i].X, points[i].Y) * _unit;
                    if (i == 0)
                        _painter.MoveTo(point);
                    else
                        _painter.LineTo(point);
                }
            }

            public void Fill(Color colour, params (float, float)[] points)
            {
                _painter.fillColor = colour;
                Trace(points);
                _painter.ClosePath();
                _painter.Fill();
            }

            public void Line(Color colour, float width, params (float, float)[] points)
            {
                _painter.strokeColor = colour;
                _painter.lineWidth = width * _unit;
                _painter.lineJoin = LineJoin.Round;
                Trace(points);
                _painter.Stroke();
            }

            public void Circle(float radius, Color colour)
            {
                _painter.fillColor = colour;
                _painter.BeginPath();
                _painter.Arc(_centre, radius * _unit, Angle.Degrees(0), Angle.Degrees(360));
                _painter.Fill();
            }

            public void Ring(float radius, Color colour, float width)
            {
                _painter.strokeColor = colour;
                _painter.lineWidth = width * _unit;
                _painter.BeginPath();
                _painter.Arc(_centre, radius * _unit, Angle.Degrees(0), Angle.Degrees(360));
                _painter.Stroke();
            }
        }
    }
}
