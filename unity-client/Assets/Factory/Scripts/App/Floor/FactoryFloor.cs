using System.Collections.Generic;
using System.Linq;
using Factory.Client;
using Factory.Contract;
using UnityEngine;

namespace Factory.App
{
    /// <summary>
    /// Builds the factory from the backend's layout and shows one moment of it. The backend says
    /// where everything stands, so the picture can't disagree with the simulation.
    /// </summary>
    public sealed class FactoryFloor : MonoBehaviour
    {
        static readonly Color[] VestColours =
        {
            new(1.00f, 0.45f, 0.05f), new(0.10f, 0.62f, 0.95f), new(0.72f, 0.85f, 0.10f),
        };

        [SerializeField] CncView cncPrefab;
        [SerializeField] RobotView robotPrefab;
        [SerializeField] ConveyorView conveyorPrefab;
        [SerializeField] EngineerView engineerPrefab;
        [SerializeField] WorkpieceView workpiecePrefab;
        [SerializeField] AreaView areaPrefab;
        [SerializeField] FinishedGoodsView finishedGoodsPrefab;
        [SerializeField] GameObject rawRackPrefab;
        [SerializeField] GameObject maintenanceRoomPrefab;
        [SerializeField] GameObject trackPrefab; // one metre of roller track along x

        readonly List<MachineView> _machines = new();
        readonly List<EngineerView> _engineers = new();
        readonly List<AreaView> _areas = new();
        Transform _content;
        FinishedGoodsView _finished;

        public Layout Layout { get; private set; }
        public IReadOnlyList<MachineView> Machines => _machines;
        public IReadOnlyList<EngineerView> Engineers => _engineers;
        public IReadOnlyList<AreaView> Areas => _areas;
        public FinishedGoodsView Finished => _finished;
        public PartBoard Parts { get; private set; }

        /// <summary>All marked areas together: x east and y north.</summary>
        public Rect Bounds => Rect.MinMaxRect(
            (float)Layout.Areas.Min(a => a.Centre.X - a.WidthM / 2),
            (float)Layout.Areas.Min(a => a.Centre.Y - a.DepthM / 2),
            (float)Layout.Areas.Max(a => a.Centre.X + a.WidthM / 2),
            (float)Layout.Areas.Max(a => a.Centre.Y + a.DepthM / 2));

        internal void Wire(CncView cnc, RobotView robot, ConveyorView conveyor, EngineerView engineer,
            WorkpieceView workpiece, AreaView area, FinishedGoodsView finishedGoods,
            GameObject rawRack, GameObject maintenanceRoom, GameObject track)
        {
            cncPrefab = cnc;
            robotPrefab = robot;
            conveyorPrefab = conveyor;
            engineerPrefab = engineer;
            workpiecePrefab = workpiece;
            areaPrefab = area;
            finishedGoodsPrefab = finishedGoods;
            rawRackPrefab = rawRack;
            maintenanceRoomPrefab = maintenanceRoom;
            trackPrefab = track;
        }

        public void Build(Layout layout)
        {
            Demolish();
            Layout = layout;
            _content = new GameObject("Factory content").transform;
            _content.SetParent(transform, false);
            foreach (var area in layout.Areas)
            {
                var view = Instantiate(areaPrefab, _content);
                view.Initialise(area);
                _areas.Add(view);
            }
            foreach (var machine in layout.Machines)
            {
                MachineView prefab = machine.Type switch
                {
                    AssetType.Cnc => cncPrefab,
                    AssetType.Robot => robotPrefab,
                    AssetType.Conveyor => conveyorPrefab,
                    _ => null,
                };
                if (prefab == null)
                {
                    Debug.LogWarning($"{machine.AssetId} has a type that this client can't show");
                    continue;
                }
                var view = Instantiate(prefab, _content);
                view.Initialise(machine, layout);
                _machines.Add(view);
            }
            for (var i = 0; i < layout.Engineers.Count; i++)
            {
                var view = Instantiate(engineerPrefab, _content);
                view.Initialise(layout.Engineers[i], VestColours[i % VestColours.Length]);
                _engineers.Add(view);
            }
            BuildSurroundings(layout);
            Parts = new PartBoard(layout, _machines, workpiecePrefab, _content);
        }

        void BuildSurroundings(Layout layout)
        {
            var raw = layout.Buffers.First(b => b.BufferId == "RAW-BUFFER");
            Instantiate(rawRackPrefab, FloorSpace.World(raw.Position), Quaternion.identity, _content);

            var room = layout.Areas.FirstOrDefault(a => a.AreaId == "AREA-MAINTENANCE");
            if (room != null)
                Instantiate(maintenanceRoomPrefab, FloorSpace.World(room.Centre),
                    Quaternion.identity, _content);

            var goods = layout.Areas.First(a => a.AreaId == "AREA-FINISHED");
            _finished = Instantiate(finishedGoodsPrefab, _content);
            _finished.Initialise(goods);

            // The powered track from the end of CONV-01 past the robots.
            var buffer = FloorSpace.World(
                layout.Buffers.First(b => b.BufferId == "ASSEMBLY-BUFFER").Position);
            var last = layout.Machines.Where(m => m.Type == AssetType.Robot)
                .Max(m => (float)m.Position.X);
            for (var x = buffer.x + 0.65f; x < last + 0.6f; x += 1)
                Instantiate(trackPrefab, new Vector3(x, 0, buffer.z), Quaternion.identity, _content);
        }

        public void Demolish()
        {
            if (_content != null)
            {
                _content.gameObject.SetActive(false);
                Destroy(_content.gameObject);
            }
            _content = null;
            _machines.Clear();
            _engineers.Clear();
            _areas.Clear();
            _finished = null;
            Parts = null;
            Layout = null;
        }

        /// <summary>Another run: none of the old one's parts may stay.</summary>
        public void ClearRun()
        {
            Parts?.Clear();
            if (_finished != null)
                _finished.Show(0);
        }

        public void Render(in Moment moment)
        {
            foreach (var machine in _machines)
                machine.Render(moment);
            foreach (var engineer in _engineers)
                engineer.Render(moment, WorkplaceOf(moment.From.Engineer(engineer.EngineerId)));
            Parts.Render(moment);
            _finished.Show(moment.From.Snapshot.Production.PartsFinished);
        }

        Vector3? WorkplaceOf(EngineerState engineer)
        {
            if (engineer?.AssetId == null || Machine(engineer.AssetId) is not { } machine)
                return null;
            if (machine is not ConveyorView)
                return machine.transform.position;
            var here = FloorSpace.World(engineer.X, engineer.Y);
            return new Vector3(here.x, 0, machine.transform.position.z); // straight at the belt
        }

        public MachineView Machine(string assetId)
        {
            foreach (var machine in _machines)
                if (machine.AssetId == assetId)
                    return machine;
            return null;
        }

        public void Select(string assetId)
        {
            foreach (var machine in _machines)
                machine.Select(machine.AssetId == assetId);
        }
    }
}
