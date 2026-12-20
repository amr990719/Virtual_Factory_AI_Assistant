using System.Linq;
using Factory.Client;
using Factory.Contract;
using UnityEngine;

namespace Factory.App
{
    /// <summary>
    /// Tool, door and progress follow the committed phase, the spindle the actual speed, the coolant
    /// the commanded flow, and the glow of the housing the measured temperature.
    /// </summary>
    public sealed class CncView : StationView
    {
        const float SpindleTurnsPerS = 3; // slow enough to see
        const float DropletsPerS = 1.6f;
        const int NominalDroplets = 8; // at a coolant boost of 1

        // Where the glow begins and is full. The limits are 85 and 95 °C.
        const float GlowFromC = 60;
        const float GlowFullC = 95;
        const float CarriageHeight = FloorSpace.GantryHeight + 0.45f;
        const float PartHeight = 0.16f;
        static readonly Color Hot = new(1.0f, 0.18f, 0.02f);

        [SerializeField] Transform head;
        [SerializeField] Transform spindle;
        [SerializeField] Transform door;
        [SerializeField] Transform progressBar;
        [SerializeField] Transform carriage;
        [SerializeField] Transform cable; // hangs from the carriage, one metre long
        [SerializeField] Transform lane; // one metre of the carriage's rail along x
        [SerializeField] Renderer[] housing;
        [SerializeField] Transform[] droplets;

        MaterialPropertyBlock _block;
        Vector3 _rack;
        Vector3 _chute;
        Vector3 _doorClosed;
        float _coolant;

        /// <summary>0 cold, 1 at the critical limit. Black if there is no measurement.</summary>
        public float Glow { get; private set; }

        /// <summary>The commanded flow relative to nominal, or 0 when nothing is cut.</summary>
        public float CoolantRate { get; private set; }

        public int DropletsShown => droplets.Count(d => d.gameObject.activeSelf);
        public Transform Head => head;
        public Transform Spindle => spindle;

        internal void Wire(Transform toolHead, Transform turning, Transform slidingDoor,
            Transform bar, Transform gantryCarriage, Transform hoistCable, Transform rail,
            Renderer[] glowing, Transform[] drops)
        {
            head = toolHead;
            spindle = turning;
            door = slidingDoor;
            progressBar = bar;
            carriage = gantryCarriage;
            cable = hoistCable;
            lane = rail;
            housing = glowing;
            droplets = drops;
        }

        public override void Initialise(MachineLayout layout, Layout factory)
        {
            base.Initialise(layout, factory);
            _doorClosed = door.localPosition;
            _rack = Slots.Raw(PositionOf(factory, "RAW-BUFFER"), 0);
            // Every machine has its own lane on the gantry, so carriages can pass each other.
            var index = factory.Machines.Where(m => m.Type == AssetType.Cnc).ToList().IndexOf(layout);
            _rack.z = transform.position.z + (index - 2) * 0.3f;
            _chute = Slots.CncOut(transform.position, 1);
            var first = _rack.x - 0.4f;
            var last = transform.position.x + 1.2f;
            lane.position = new Vector3((first + last) / 2, CarriageHeight + 0.16f, _rack.z);
            lane.localScale = new Vector3(last - first, 1, 1);
            ShowGlow(null);
        }

        protected override void Show(Machine machine, CyclePoint point, in Moment moment)
        {
            head.localPosition = CncMotion.Tool(point, out var cutting);
            var speed = moment.Blend(
                machine.SpeedActualRatio ?? 0, moment.To.Machine(AssetId)?.SpeedActualRatio ?? 0);
            var turn = moment.Delta * speed * SpindleTurnsPerS * 360;
            spindle.Rotate(0, (float)(turn % 360), 0, Space.Self);

            door.localPosition = _doorClosed + new Vector3(0.98f * CncMotion.DoorOpening(point), 0, 0);
            progressBar.gameObject.SetActive(point.Active);
            progressBar.localScale = new Vector3(Mathf.Max(0.001f, (float)point.Share), 1, 1);

            var cuts = cutting && machine.OperatingState == OperatingState.Running;
            CoolantRate = cuts ? (float)(machine.CoolantBoost ?? 1) : 0;
            ShowCoolant((float)moment.Delta);
            ShowCarriage(point);

            var sensor = moment.From.Sensor(AssetId, SensorKind.Temperature);
            var next = moment.To.Sensor(AssetId, SensorKind.Temperature);
            double? measured = sensor?.Value;
            if (measured != null && next?.Value != null)
                measured = moment.Blend(measured.Value, next.Value.Value);
            ShowGlow(measured);
        }

        void ShowGlow(double? temperature)
        {
            Glow = temperature == null
                ? 0
                : Mathf.InverseLerp(GlowFromC, GlowFullC, (float)temperature.Value);
            _block ??= new MaterialPropertyBlock();
            _block.SetColor(ShaderIds.EmissionColor, Hot * (Glow * Glow * 1.4f));
            foreach (var part in housing)
                part.SetPropertyBlock(_block);
        }

        void ShowCoolant(float delta)
        {
            _coolant = Mathf.Repeat(_coolant + delta * CoolantRate * DropletsPerS, 1);
            var count = Mathf.RoundToInt(NominalDroplets * CoolantRate);
            var nozzle = head.localPosition + new Vector3(0.22f, 0.02f, 0.02f);
            var target = new Vector3(
                head.localPosition.x, CncMotion.Fixture.y + 0.2f, head.localPosition.z);
            for (var i = 0; i < droplets.Length; i++)
            {
                var shown = i < count;
                if (droplets[i].gameObject.activeSelf != shown)
                    droplets[i].gameObject.SetActive(shown);
                if (!shown)
                    continue;
                var along = Mathf.Repeat(_coolant + i / (float)count, 1);
                var drop = new Vector3(0, along * along * 0.05f, 0);
                droplets[i].localPosition = Vector3.Lerp(nozzle, target, along) - drop;
            }
        }

        void ShowCarriage(CyclePoint point)
        {
            // It waits over the machine while the part is let down, then goes back for the next.
            var p = (float)point.Progress;
            var here = transform.position;
            var x = _rack.x;
            var partY = FloorSpace.GantryHeight;
            switch (point.Phase)
            {
                case "LOAD":
                    var part = CncMotion.LoadPath(p, _rack, transform.TransformPoint(CncMotion.Fixture));
                    x = part.x;
                    partY = part.y;
                    break;
                case "ROUGH":
                    x = Mathf.Lerp(here.x, _rack.x, Mathf.SmoothStep(0, 1, p * 2));
                    break;
            }
            carriage.position = new Vector3(x, CarriageHeight, _rack.z);
            cable.localScale = new Vector3(1, CarriageHeight - partY - PartHeight, 1);
        }

        public override Pose PartPose(CyclePoint point)
        {
            var fixture = transform.TransformPoint(CncMotion.Fixture);
            var position = point.Phase switch
            {
                "LOAD" => CncMotion.LoadPath((float)point.Progress, _rack, fixture),
                "UNLOAD" => CncMotion.UnloadPath((float)point.Progress, fixture, _chute),
                _ => fixture,
            };
            return new Pose(position, Quaternion.identity);
        }
    }
}
