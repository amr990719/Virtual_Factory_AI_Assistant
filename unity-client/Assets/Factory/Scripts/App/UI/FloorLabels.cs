using System.Collections.Generic;
using Factory.Client;
using Factory.Contract;
using UnityEngine;
using UnityEngine.UIElements;

namespace Factory.App
{
    /// <summary>Names, states and counts over the things on the floor. Never in the way of a click.</summary>
    public sealed class FloorLabels
    {
        sealed class Tag
        {
            public VisualElement Anchor; // moved over the floor
            public VisualElement Box; // centred above the anchor
            public Vector3 Point;
            public Label Text;
        }

        sealed class MachineTag
        {
            public Tag Tag;
            public MachineView View;
            public StatusIcon StateIcon;
            public Label State;
            public VisualElement HealthRow;
            public StatusIcon HealthIcon;
            public Label Health;
        }

        const float FarM = 26;

        readonly VisualElement _layer;
        readonly List<Tag> _tags = new();
        readonly List<MachineTag> _machines = new();
        readonly List<(Tag Tag, EngineerView View)> _engineers = new();
        readonly Dictionary<string, Tag> _buffers = new();
        readonly List<Rect> _taken = new();
        Tag _finished;

        public FloorLabels(VisualElement layer) => _layer = layer;

        public int Count => _tags.Count;

        public void Clear()
        {
            _layer.Clear();
            _tags.Clear();
            _machines.Clear();
            _engineers.Clear();
            _buffers.Clear();
            _finished = null;
        }

        public void OnLayout(Layout layout, FactoryFloor floor)
        {
            Clear();
            foreach (var area in floor.Areas)
                Make("area-label", area.LabelPoint).Text.text = area.DisplayName;
            foreach (var buffer in layout.Buffers)
            {
                var position = FloorSpace.World(buffer.Position);
                var point = buffer.BufferId switch
                {
                    "RAW-BUFFER" => position + new Vector3(0, 1.5f, 0),
                    "ASSEMBLY-BUFFER" => Slots.Assembly(position, 2) - new Vector3(0, 0.6f, 0.9f),
                    _ => buffer.AnchorId.StartsWith("CNC")
                        ? Slots.CncOut(position, 1) + new Vector3(0, 0.45f, 0)
                        : Slots.RobotOut(position) + new Vector3(0, 0.45f, 0),
                };
                _buffers[buffer.BufferId] = Make("count-label", point);
            }
            _finished = Make("count-label", floor.Finished.LabelPoint);
            foreach (var engineer in floor.Engineers)
            {
                var tag = Make("engineer-label", Vector3.zero);
                tag.Text.text = engineer.DisplayName;
                _engineers.Add((tag, engineer));
            }
            foreach (var machine in floor.Machines)
                _machines.Add(Make(machine));
        }

        Tag Make(string style, Vector3 point)
        {
            var text = Elements.Text(style);
            var tag = new Tag { Text = text, Point = point, Box = Elements.Box("floor-label", text) };
            tag.Anchor = Elements.Box("floor-anchor", tag.Box);
            tag.Anchor.usageHints = UsageHints.DynamicTransform;
            foreach (var part in new[] { tag.Anchor, tag.Box, text })
                part.pickingMode = PickingMode.Ignore;
            _layer.Add(tag.Anchor);
            _tags.Add(tag);
            return tag;
        }

        MachineTag Make(MachineView view)
        {
            var tag = Make("asset-label-name", view.LabelPoint);
            tag.Text.text = view.AssetId;
            tag.Text.RemoveFromHierarchy();
            var made = new MachineTag
            {
                Tag = tag,
                View = view,
                StateIcon = new StatusIcon(),
                State = new Label(),
                HealthIcon = new StatusIcon(),
                Health = new Label(),
            };
            tag.Box.AddToClassList("asset-label");
            tag.Box.Add(Elements.Box("asset-label-row", made.StateIcon, tag.Text, made.State));
            made.State.AddToClassList("asset-label-state");
            tag.Box.Add(made.HealthRow =
                Elements.Box("asset-label-row", made.HealthIcon, made.Health));
            tag.Box.Query<VisualElement>().ForEach(e => e.pickingMode = PickingMode.Ignore);
            return made;
        }

        /// <summary>A new step is shown.</summary>
        public void Show(Frame frame)
        {
            foreach (var machine in _machines)
            {
                if (frame.Machine(machine.View.AssetId) is not { } state)
                    continue;
                machine.StateIcon.Shape = StatusIcon.For(state.OperatingState);
                machine.State.text = Texts.State(state.OperatingState);
                machine.HealthRow.ShowIf(state.Health != Health.Normal);
                machine.HealthIcon.Shape = StatusIcon.For(state.Health);
                machine.Health.text = Texts.HealthOf(state, frame.Snapshot);
            }
            foreach (var buffer in frame.Snapshot.Buffers)
            {
                if (!_buffers.TryGetValue(buffer.BufferId, out var tag))
                    continue;
                var always = buffer.BufferId is "RAW-BUFFER" or "ASSEMBLY-BUFFER";
                tag.Text.text = buffer.BufferId switch
                {
                    "RAW-BUFFER" => $"Raw parts {buffer.Count}/{buffer.Capacity}",
                    "ASSEMBLY-BUFFER" => $"Assembly queue {buffer.Count}/{buffer.Capacity}",
                    _ => $"{buffer.Count}/{buffer.Capacity}",
                };
                tag.Text.ShowIf(always || buffer.Count > 0);
            }
            _finished.Text.text = $"Finished {frame.Snapshot.Production.PartsFinished}";
        }

        /// <summary>Follows the camera and the engineers. Called for every picture.</summary>
        public void Place(Camera camera, float distance)
        {
            if (_layer.panel == null)
                return;
            foreach (var (tag, view) in _engineers)
                tag.Point = view.LabelPoint;
            foreach (var machine in _machines)
                machine.Tag.Box.EnableInClassList("asset-label--selected", machine.View.Selected);
            // From far away there is only room for the names. The icon still shows the state.
            _layer.EnableInClassList("labels--far", distance > FarM);
            _taken.Clear();
            foreach (var tag in _tags)
            {
                var screen = camera.WorldToScreenPoint(tag.Point);
                tag.Anchor.ShowIf(screen.z > 0);
                if (screen.z <= 0)
                    continue;
                var point = _layer.WorldToLocal(RuntimePanelUtils.ScreenToPanel(
                    _layer.panel, new Vector2(screen.x, Screen.height - screen.y)));
                if (tag.Text.ClassListContains("asset-label-name"))
                    point.y = FreeHeight(point, tag.Box.layout.size);
                tag.Anchor.style.translate = new Translate(point.x, point.y);
            }
        }

        /// <summary>Moves a machine's label up until it covers no other machine's.</summary>
        float FreeHeight(Vector2 point, Vector2 size)
        {
            if (float.IsNaN(size.x)) // not measured yet
                return point.y;
            var place = new Rect(point.x - size.x / 2, point.y - size.y, size.x, size.y);
            for (var i = 0; i < _taken.Count; i++)
                if (_taken[i].Overlaps(place))
                {
                    place.y = _taken[i].yMin - size.y - 1;
                    i = -1; // it may cover another one there
                }
            _taken.Add(place);
            return place.yMax;
        }

        /// <summary>Where the machines' labels are, for the tests.</summary>
        internal IReadOnlyList<Rect> MachineLabels => _taken;

        internal string TextOf(string assetId)
        {
            foreach (var machine in _machines)
                if (machine.View.AssetId == assetId)
                    return machine.HealthRow.IsShown()
                        ? $"{machine.State.text} {machine.Health.text}"
                        : machine.State.text;
            return null;
        }
    }
}
