using System.Linq;
using Factory.Client;
using Factory.Contract;
using UnityEngine;

namespace Factory.App
{
    /// <summary>The belt moves at its measured speed, and parts are where the backend says.</summary>
    public sealed class ConveyorView : MachineView
    {
        public const float Width = 0.7f;
        const float StandstillMPerS = 0.05f; // the speed sensor has noise
        const float StripeM = 0.5f; // length of one repetition of the belt's texture
        const float DrumRadius = 0.12f;

        [SerializeField] Transform belt;
        [SerializeField] Transform leftRail;
        [SerializeField] Transform rightRail;
        [SerializeField] Transform startDrum;
        [SerializeField] Transform endDrum;
        [SerializeField] Transform motor;
        [SerializeField] GameObject legs;
        [SerializeField] BoxCollider box;

        ConveyorLayout _conveyor;
        Renderer _belt;
        MaterialPropertyBlock _block;
        double _lastSpeed;

        /// <summary>How far the belt has moved since the start, in metres.</summary>
        public double Travelled { get; private set; }

        /// <summary>The speed that is shown, in m/s.</summary>
        public double Speed { get; private set; }

        internal void Wire(Transform beltBody, Transform left, Transform right, Transform first,
            Transform last, Transform drive, GameObject legTemplate, BoxCollider boxCollider)
        {
            belt = beltBody;
            leftRail = left;
            rightRail = right;
            startDrum = first;
            endDrum = last;
            motor = drive;
            legs = legTemplate;
            box = boxCollider;
        }

        public override void Initialise(MachineLayout layout, Layout factory)
        {
            base.Initialise(layout, factory);
            _conveyor = factory.Conveyors.First(c => c.AssetId == layout.AssetId);
            var start = FloorSpace.World(_conveyor.Start);
            var end = FloorSpace.World(_conveyor.End);
            var length = (float)_conveyor.LengthM;
            // Local +x runs along the belt.
            transform.SetPositionAndRotation(
                (start + end) / 2, Quaternion.FromToRotation(Vector3.right, end - start));

            belt.localScale = new Vector3(length, belt.localScale.y, belt.localScale.z);
            foreach (var rail in new[] { leftRail, rightRail })
                rail.localScale = new Vector3(length + 0.2f, rail.localScale.y, rail.localScale.z);
            startDrum.localPosition = new Vector3(
                -length / 2, startDrum.localPosition.y, startDrum.localPosition.z);
            endDrum.localPosition = new Vector3(
                length / 2, endDrum.localPosition.y, endDrum.localPosition.z);
            motor.localPosition = new Vector3(
                length / 2 - 0.45f, motor.localPosition.y, motor.localPosition.z);
            box.size = new Vector3(length, 1.1f, Width + 0.3f);
            box.center = new Vector3(0, 0.55f, 0);
            PlaceLegs(length);
            _belt = belt.GetComponent<Renderer>();
            _block = new MaterialPropertyBlock();
            ShowBelt();
        }

        void PlaceLegs(float length)
        {
            var pairs = Mathf.Max(2, Mathf.RoundToInt(length / 2.5f) + 1);
            for (var i = 0; i < pairs; i++)
            {
                var pair = i == 0 ? legs : Instantiate(legs, legs.transform.parent);
                pair.transform.localPosition = new Vector3(
                    Mathf.Lerp(-length / 2 + 0.3f, length / 2 - 0.3f, i / (pairs - 1f)), 0, 0);
            }
        }

        protected override void Show(Machine machine, in Moment moment)
        {
            var sensor = moment.From.Sensor(AssetId, SensorKind.BeltSpeed);
            if (sensor?.Value != null)
                _lastSpeed = sensor.Value.Value;
            else if (machine.OperatingState is OperatingState.Stopped or OperatingState.Maintenance)
                _lastSpeed = 0; // without a reading, at least don't contradict the state
            Speed = System.Math.Abs(_lastSpeed) < StandstillMPerS ? 0 : _lastSpeed;
            if (moment.Delta == 0 || Speed == 0)
                return;
            Travelled += moment.Delta * Speed;
            var turn = (float)(moment.Delta * Speed / DrumRadius * Mathf.Rad2Deg % 360);
            startDrum.Rotate(0, turn, 0, Space.Self);
            endDrum.Rotate(0, turn, 0, Space.Self);
            ShowBelt();
        }

        void ShowBelt()
        {
            var length = (float)_conveyor.LengthM;
            var offset = (float)(-Travelled / StripeM % 1);
            _block.SetVector(ShaderIds.BaseMapOffset, new Vector4(length / StripeM, 1, offset, 0));
            _belt.SetPropertyBlock(_block);
        }

        /// <summary>A part at this distance from the start of the belt.</summary>
        public Pose PartPose(double positionM)
        {
            var start = FloorSpace.World(_conveyor.Start, FloorSpace.WorkHeight);
            var end = FloorSpace.World(_conveyor.End, FloorSpace.WorkHeight);
            return new Pose(
                Vector3.Lerp(start, end, (float)(positionM / _conveyor.LengthM)),
                Quaternion.identity);
        }
    }
}
