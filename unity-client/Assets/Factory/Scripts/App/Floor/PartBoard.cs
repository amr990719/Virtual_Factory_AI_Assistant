using System.Collections.Generic;
using System.Linq;
using Factory.Client;
using Factory.Contract;
using UnityEngine;

namespace Factory.App
{
    /// <summary>
    /// Shows exactly the parts that the backend knows, one object per `part_id`. Between two steps a
    /// part moves from where it was to where it will be. Objects are reused, never identities.
    /// </summary>
    public sealed class PartBoard
    {
        readonly Dictionary<string, StationView> _stations = new();
        readonly Dictionary<string, ConveyorView> _conveyors = new();
        readonly Dictionary<string, Vector3> _buffers = new();
        readonly Dictionary<string, WorkpieceView> _shown = new();
        readonly Stack<WorkpieceView> _free = new();
        readonly List<string> _gone = new();
        readonly WorkpieceView _prefab;
        readonly Transform _parent;
        readonly Vector3 _supply;
        readonly Vector3 _goods;

        public PartBoard(Layout layout, IEnumerable<MachineView> machines, WorkpieceView prefab,
            Transform parent)
        {
            _prefab = prefab;
            _parent = parent;
            foreach (var machine in machines)
            {
                if (machine is StationView station)
                    _stations[machine.AssetId] = station;
                else if (machine is ConveyorView conveyor)
                    _conveyors[machine.AssetId] = conveyor;
            }
            foreach (var buffer in layout.Buffers)
                _buffers[buffer.BufferId] = FloorSpace.World(buffer.Position);
            var raw = layout.Areas.First(a => a.AreaId == "AREA-RAW");
            _supply = FloorSpace.World(raw.Centre.X - raw.WidthM / 2 - 0.6, raw.Centre.Y, 0.5f);
            var goods = layout.Areas.First(a => a.AreaId == "AREA-FINISHED");
            _goods = FloorSpace.World(goods.Centre.X - goods.WidthM / 2 + 0.4, goods.Centre.Y, 0.5f);
        }

        public IReadOnlyDictionary<string, WorkpieceView> Shown => _shown;

        /// <summary>Objects that were ever made. It stays close to the most parts at a time.</summary>
        public int ObjectCount => _shown.Count + _free.Count;

        public void Clear()
        {
            foreach (var view in _shown.Values)
                Release(view);
            _shown.Clear();
        }

        public void Render(in Moment moment)
        {
            _gone.Clear();
            foreach (var id in _shown.Keys)
                if (moment.From.Part(id) == null && moment.To.Part(id) == null)
                    _gone.Add(id);
            foreach (var id in _gone)
            {
                Release(_shown[id]);
                _shown.Remove(id);
            }
            foreach (var part in moment.From.Snapshot.Workpieces)
                Show(part, moment.To.Part(part.PartId), moment);
            if (moment.Alpha > 0)
                foreach (var part in moment.To.Snapshot.Workpieces)
                    if (moment.From.Part(part.PartId) == null)
                        Show(null, part, moment); // it arrives during this step
        }

        void Show(Workpiece from, Workpiece to, in Moment moment)
        {
            var current = from ?? to;
            if (!_shown.TryGetValue(current.PartId, out var view))
                _shown[current.PartId] = view = Take(current.PartId);

            Pose pose;
            var worked = false;
            if (from != null && _stations.TryGetValue(from.OwnerId, out var station)
                             && station.Point.Active && station.Point.PartId == from.PartId
                             && to?.OwnerId == from.OwnerId)
            {
                pose = station.PartPose(station.Point); // in the same machine: follow its cycle
                worked = Worked(station.Point);
            }
            else
            {
                var start = from != null ? PoseOf(from, moment.From) : At(_supply);
                var end = to != null ? PoseOf(to, moment.To)
                    : moment.Alpha > 0 && from.Stage == PartStage.Outbound ? At(_goods)
                    : start; // scrapped where it was
                var alpha = (float)moment.Alpha;
                pose = new Pose(
                    Vector3.Lerp(start.position, end.position, alpha),
                    Quaternion.Slerp(start.rotation, end.rotation, alpha));
                if (from != null && _stations.TryGetValue(from.OwnerId, out station))
                    worked = to?.OwnerId != from.OwnerId || Worked(station.Point);
            }
            view.Show(current.Stage, worked, pose);
        }

        static bool Worked(CyclePoint point) =>
            point.Phase is "FINISH" or "UNLOAD" or "PLACE" or "RETURN";

        Vector3 PartPosition(Workpiece part) => part.Stage switch
        {
            PartStage.RawBuffer => Slots.Raw(_buffers[part.OwnerId], part.Slot ?? 0),
            PartStage.AssemblyBuffer => Slots.Assembly(_buffers[part.OwnerId], part.Slot ?? 0),
            PartStage.CncOutput => Slots.CncOut(_buffers[part.OwnerId], part.Slot ?? 0),
            PartStage.RobotOutput => Slots.RobotOut(_buffers[part.OwnerId]),
            _ => _goods,
        };

        Pose PoseOf(Workpiece part, Frame frame)
        {
            if (_conveyors.TryGetValue(part.OwnerId, out var conveyor))
                return conveyor.PartPose(part.PositionM ?? 0);
            if (_stations.TryGetValue(part.OwnerId, out var station))
                return station.PartPose(frame);
            return At(_buffers.ContainsKey(part.OwnerId) ? PartPosition(part) : _goods);
        }

        static Pose At(Vector3 position) => new(position, Quaternion.identity);

        WorkpieceView Take(string partId)
        {
            var view = _free.Count > 0 ? _free.Pop() : Object.Instantiate(_prefab, _parent);
            view.Assign(partId);
            return view;
        }

        void Release(WorkpieceView view)
        {
            view.Release();
            _free.Push(view);
        }
    }
}
