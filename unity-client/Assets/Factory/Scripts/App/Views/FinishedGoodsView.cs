using System.Collections.Generic;
using Factory.Contract;
using UnityEngine;

namespace Factory.App
{
    /// <summary>
    /// One box per finished part, until the pallets are full. The contract only counts finished
    /// parts, so a box has no identity. The label gives the exact number.
    /// </summary>
    public sealed class FinishedGoodsView : MonoBehaviour
    {
        const int Columns = 3;
        const int Rows = 4;
        const int Layers = 3;

        [SerializeField] GameObject pallet;
        [SerializeField] GameObject box;

        readonly List<GameObject> _boxes = new();
        int _shown = -1;

        public int Count { get; private set; }
        public Vector3 LabelPoint { get; private set; }

        internal void Wire(GameObject palletTemplate, GameObject boxTemplate)
        {
            pallet = palletTemplate;
            box = boxTemplate;
        }

        public void Initialise(AreaLayout area)
        {
            transform.position = FloorSpace.World(area.Centre);
            LabelPoint = transform.position + new Vector3(0, 2.2f, 0);
            foreach (var z in new[] { -1.55f, 1.55f })
            {
                var stand = Instantiate(pallet, transform);
                stand.transform.localPosition = new Vector3(0.35f, 0, z);
                stand.SetActive(true);
                for (var i = 0; i < Columns * Rows * Layers; i++)
                {
                    var one = Instantiate(box, stand.transform);
                    one.transform.localPosition = new Vector3(
                        0.55f * (i % Columns - 1), 0.16f + 0.37f * (i / (Columns * Rows)),
                        0.55f * (i / Columns % Rows - 1.5f));
                    one.SetActive(false);
                    _boxes.Add(one);
                }
            }
            Show(0);
        }

        public void Show(int finished)
        {
            Count = finished;
            var shown = Mathf.Min(finished, _boxes.Count);
            if (shown == _shown)
                return;
            _shown = shown;
            for (var i = 0; i < _boxes.Count; i++)
                if (_boxes[i].activeSelf != i < shown)
                    _boxes[i].SetActive(i < shown);
        }
    }
}
