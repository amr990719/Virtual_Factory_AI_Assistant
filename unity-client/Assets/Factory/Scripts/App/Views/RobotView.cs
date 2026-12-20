using Factory.Client;
using Factory.Contract;
using UnityEngine;

namespace Factory.App
{
    /// <summary>
    /// Four joints: base, shoulder, elbow and wrist, each a child of the one before. The committed
    /// phase gives the gripper's position, and that gives the angles.
    /// </summary>
    public sealed class RobotView : StationView
    {
        public const float UpperArm = 0.95f;
        public const float Forearm = 0.95f;

        /// <summary>From the wrist joint down to the bottom of a gripped part.</summary>
        public const float WristToPart = 0.62f;

        [SerializeField] Transform yaw;
        [SerializeField] Transform shoulder;
        [SerializeField] Transform elbow;
        [SerializeField] Transform wrist;
        [SerializeField] Transform leftFinger;
        [SerializeField] Transform rightFinger;

        Vector3 _lane;

        public Transform Wrist => wrist;

        internal void Wire(Transform yawJoint, Transform shoulderJoint, Transform elbowJoint,
            Transform wristJoint, Transform left, Transform right)
        {
            yaw = yawJoint;
            shoulder = shoulderJoint;
            elbow = elbowJoint;
            wrist = wristJoint;
            leftFinger = left;
            rightFinger = right;
        }

        public override void Initialise(MachineLayout layout, Layout factory)
        {
            base.Initialise(layout, factory);
            _lane = transform.InverseTransformPoint(
                Slots.Assembly(PositionOf(factory, "ASSEMBLY-BUFFER"), 0));
            Bend(RobotMotion.Gripper(default));
        }

        protected override void Show(Machine machine, CyclePoint point, in Moment moment) =>
            Bend(RobotMotion.Gripper(point));

        void Bend(GripperPose gripper)
        {
            var wristTarget = gripper.Position + Vector3.up * WristToPart;
            var angles = ArmAngles.Reach(wristTarget - shoulder.localPosition - yaw.localPosition,
                UpperArm, Forearm);
            yaw.localRotation = Quaternion.Euler(0, angles.Yaw, 0);
            shoulder.localRotation = Quaternion.Euler(angles.Shoulder, 0, 0);
            elbow.localRotation = Quaternion.Euler(angles.Elbow, 0, 0);
            wrist.localRotation = Quaternion.Euler(angles.Wrist, 0, 0);
            var gap = Mathf.Lerp(0.27f, 0.2f, gripper.Grip);
            leftFinger.localPosition = new Vector3(-gap, leftFinger.localPosition.y, 0);
            rightFinger.localPosition = new Vector3(gap, rightFinger.localPosition.y, 0);
        }

        public override Pose PartPose(CyclePoint point)
        {
            var local = RobotMotion.Part(point, _lane);
            // A carried part turns with the arm. At the pick and place poses that is a half turn.
            var angle = point.Phase is null or "APPROACH" or "RETURN"
                ? 0
                : Mathf.Atan2(local.x, local.z) * Mathf.Rad2Deg;
            return new Pose(
                transform.TransformPoint(local), transform.rotation * Quaternion.Euler(0, angle, 0));
        }
    }
}
