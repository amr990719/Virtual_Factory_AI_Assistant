using System.Linq;
using Factory.Client;
using Factory.Contract;
using UnityEngine;

namespace Factory.App
{
    /// <summary>
    /// One of the ten assets. Shows what the backend committed and decides nothing. The geometry
    /// below it can be replaced without changing the ID or the behaviour.
    /// </summary>
    public abstract class MachineView : MonoBehaviour
    {
        [SerializeField] Transform labelAnchor;
        [SerializeField] GameObject selection;
        [SerializeField] StackLight stackLight;

        public MachineLayout Layout { get; private set; }
        public string AssetId => Layout.AssetId;
        public Vector3 LabelPoint => labelAnchor.position;
        public bool Selected => selection.activeSelf;
        public StackLight StackLight => stackLight;

        internal void Wire(Transform label, GameObject ring, StackLight light)
        {
            labelAnchor = label;
            selection = ring;
            stackLight = light;
        }

        public virtual void Initialise(MachineLayout layout, Layout factory)
        {
            Layout = layout;
            name = layout.AssetId;
            transform.SetPositionAndRotation(
                FloorSpace.World(layout.Position), FloorSpace.Heading(layout.HeadingDeg));
            Select(false);
        }

        public void Select(bool selected) => selection.SetActive(selected);

        public void Render(in Moment moment)
        {
            var machine = moment.From.Machine(AssetId);
            if (machine == null)
                return;
            stackLight.Show(machine.OperatingState, machine.Health);
            Show(machine, moment);
        }

        protected abstract void Show(Machine machine, in Moment moment);
    }

    /// <summary>A machine that works on one part at a time, in the phases of a cycle.</summary>
    public abstract class StationView : MachineView
    {
        Cycle _cycle;

        /// <summary>What is shown now.</summary>
        public CyclePoint Point { get; private set; }

        public override void Initialise(MachineLayout layout, Layout factory)
        {
            base.Initialise(layout, factory);
            _cycle = new Cycle(layout.Cycle, factory.StepS);
            Point = default;
        }

        protected sealed override void Show(Machine machine, in Moment moment)
        {
            Point = _cycle.Between(machine, moment.To.Machine(AssetId), moment.Alpha);
            Show(machine, Point, moment);
        }

        protected abstract void Show(Machine machine, CyclePoint point, in Moment moment);

        /// <summary>Where the part of a cycle is, in world space.</summary>
        public abstract Pose PartPose(CyclePoint point);

        /// <summary>The same for a committed state.</summary>
        public Pose PartPose(Frame frame) => PartPose(_cycle.Of(frame.Machine(AssetId)));

        protected static Vector3 PositionOf(Layout factory, string bufferId) =>
            FloorSpace.World(factory.Buffers.First(b => b.BufferId == bufferId).Position);
    }
}
