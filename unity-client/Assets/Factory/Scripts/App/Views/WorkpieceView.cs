using Factory.Contract;
using UnityEngine;

namespace Factory.App
{
    /// <summary>One part, identified by its `part_id` for as long as it exists.</summary>
    public sealed class WorkpieceView : MonoBehaviour
    {
        [SerializeField] GameObject raw;
        [SerializeField] GameObject machined;
        [SerializeField] GameObject assembled;

        public string PartId { get; private set; }
        public PartStage Stage { get; private set; }

        internal void Wire(GameObject rawShape, GameObject machinedShape, GameObject assembledShape)
        {
            raw = rawShape;
            machined = machinedShape;
            assembled = assembledShape;
        }

        public void Assign(string partId)
        {
            PartId = partId;
            name = partId;
            gameObject.SetActive(true);
        }

        public void Release()
        {
            PartId = null;
            name = "Free workpiece";
            gameObject.SetActive(false);
        }

        /// <param name="worked">The current machine has finished the part.</param>
        public void Show(PartStage stage, bool worked, Pose pose)
        {
            Stage = stage;
            var isRaw = stage is PartStage.RawBuffer || (stage is PartStage.Machining && !worked);
            var isAssembled = stage is PartStage.RobotOutput or PartStage.Outbound
                                  or PartStage.Finished
                              || (stage is PartStage.Assembly && worked);
            Toggle(raw, isRaw);
            Toggle(assembled, isAssembled);
            Toggle(machined, !isRaw && !isAssembled);
            transform.SetPositionAndRotation(pose.position, pose.rotation);
        }

        static void Toggle(GameObject shape, bool visible)
        {
            if (shape.activeSelf != visible)
                shape.SetActive(visible);
        }
    }
}
