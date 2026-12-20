using Factory.Client;
using Factory.Contract;
using UnityEngine;

namespace Factory.App
{
    /// <summary>
    /// An engineer, where the backend says. The legs move with the distance walked, and the arms
    /// work with factory time, so both stop in a pause.
    /// </summary>
    public sealed class EngineerView : MonoBehaviour
    {
        const float StrideM = 0.75f;
        const float WorkStrokesPerS = 0.8f;

        [SerializeField] Transform body;
        [SerializeField] Transform leftLeg;
        [SerializeField] Transform rightLeg;
        [SerializeField] Transform leftArm;
        [SerializeField] Transform rightArm;
        [SerializeField] GameObject tablet;
        [SerializeField] GameObject wrench;
        [SerializeField] Renderer[] vest;
        [SerializeField] Transform labelAnchor;

        float _walked;

        public string EngineerId { get; private set; }
        public string DisplayName { get; private set; }
        public EngineerPhase Phase { get; private set; }
        public Vector3 LabelPoint => labelAnchor.position;

        internal void Wire(Transform figure, Transform legL, Transform legR, Transform armL,
            Transform armR, GameObject tabletObject, GameObject wrenchObject, Renderer[] vestParts,
            Transform label)
        {
            body = figure;
            leftLeg = legL;
            rightLeg = legR;
            leftArm = armL;
            rightArm = armR;
            tablet = tabletObject;
            wrench = wrenchObject;
            vest = vestParts;
            labelAnchor = label;
        }

        public void Initialise(EngineerLayout layout, Color colour)
        {
            EngineerId = layout.EngineerId;
            DisplayName = layout.Name;
            name = layout.EngineerId;
            transform.SetPositionAndRotation(FloorSpace.World(layout.Home), Quaternion.Euler(0, 180, 0));
            var block = new MaterialPropertyBlock();
            block.SetColor(ShaderIds.BaseColor, colour);
            foreach (var part in vest)
                part.SetPropertyBlock(block);
        }

        /// <param name="workplace">What the engineer looks at while working.</param>
        public void Render(in Moment moment, Vector3? workplace)
        {
            var from = moment.From.Engineer(EngineerId);
            if (from == null)
                return;
            var to = moment.To.Engineer(EngineerId) ?? from;
            Phase = from.Phase;
            var before = transform.position;
            var now = FloorSpace.World(
                moment.Blend(from.X, to.X), moment.Blend(from.Y, to.Y));
            transform.position = now;

            var course = FloorSpace.World(to.X - from.X, to.Y - from.Y);
            var walking = course.sqrMagnitude > 1e-6f;
            if (walking)
                transform.rotation = Quaternion.LookRotation(course);
            else if (workplace != null && Phase is EngineerPhase.Inspecting
                         or EngineerPhase.AwaitingDecision or EngineerPhase.Repairing)
                LookAt(workplace.Value);
            else if (Phase == EngineerPhase.Home)
                transform.rotation = Quaternion.Euler(0, 180, 0);

            if (moment.Delta > 0)
                _walked += Vector3.Distance(before, now);
            Pose(walking, (float)moment.Time);
        }

        void LookAt(Vector3 point)
        {
            var course = point - transform.position;
            course.y = 0;
            if (course.sqrMagnitude > 1e-4f)
                transform.rotation = Quaternion.LookRotation(course);
        }

        void Pose(bool walking, float time)
        {
            var inspecting = Phase is EngineerPhase.Inspecting or EngineerPhase.AwaitingDecision;
            var repairing = Phase == EngineerPhase.Repairing;
            tablet.SetActive(inspecting && !walking);
            wrench.SetActive(repairing && !walking);

            var swing = walking ? 32 * Mathf.Sin(_walked / StrideM * Mathf.PI) : 0;
            leftLeg.localRotation = Quaternion.Euler(swing, 0, 0);
            rightLeg.localRotation = Quaternion.Euler(-swing, 0, 0);
            var left = -swing * 0.8f;
            var right = swing * 0.8f;
            var lean = 0f;
            if (!walking && inspecting)
            {
                left = -70;
                right = -55 + 6 * Mathf.Sin(time * 2);
            }
            else if (!walking && repairing)
            {
                left = -60;
                right = -75 + 22 * Mathf.Sin(time * WorkStrokesPerS * 2 * Mathf.PI);
                lean = 14;
            }
            leftArm.localRotation = Quaternion.Euler(left, 0, 0);
            rightArm.localRotation = Quaternion.Euler(right, 0, 0);
            body.localRotation = Quaternion.Euler(lean, 0, 0);
        }
    }
}
