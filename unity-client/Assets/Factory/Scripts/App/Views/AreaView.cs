using Factory.Contract;
using UnityEngine;

namespace Factory.App
{
    /// <summary>A named area, marked on the floor.</summary>
    public sealed class AreaView : MonoBehaviour
    {
        const float LineM = 0.08f;

        [SerializeField] Transform surface;
        [SerializeField] Transform[] lines; // north, south, west, east

        public string DisplayName { get; private set; }

        /// <summary>Where its name is shown: in front of the southern edge.</summary>
        public Vector3 LabelPoint { get; private set; }

        internal void Wire(Transform floor, Transform[] borders)
        {
            surface = floor;
            lines = borders;
        }

        public void Initialise(AreaLayout area)
        {
            var width = (float)area.WidthM;
            var depth = (float)area.DepthM;
            name = area.AreaId;
            DisplayName = area.Name;
            transform.position = FloorSpace.World(area.Centre);
            LabelPoint = transform.position - new Vector3(0, 0, depth / 2 + 0.55f);
            surface.localScale = new Vector3(width, surface.localScale.y, depth);
            for (var i = 0; i < 4; i++)
            {
                var alongX = i < 2;
                var side = i % 2 == 0 ? 1 : -1;
                if (!alongX)
                    side = -side;
                lines[i].localPosition = alongX
                    ? new Vector3(0, lines[i].localPosition.y, side * depth / 2)
                    : new Vector3(side * width / 2, lines[i].localPosition.y, 0);
                lines[i].localScale = new Vector3(
                    alongX ? width + LineM : LineM, lines[i].localScale.y,
                    alongX ? LineM : depth + LineM);
            }
        }
    }
}
