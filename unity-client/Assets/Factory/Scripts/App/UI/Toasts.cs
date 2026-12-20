using System.Collections.Generic;
using UnityEngine;
using UnityEngine.UIElements;

namespace Factory.App
{
    /// <summary>Short messages that go away by themselves.</summary>
    public sealed class Toasts
    {
        const float ShownS = 6;
        const int Most = 4;

        readonly VisualElement _container;
        readonly Queue<(VisualElement Element, float Until)> _shown = new();

        public Toasts(VisualElement container) => _container = container;

        public string Latest { get; private set; }

        public void Show(IconShape icon, string text)
        {
            Latest = text;
            var toast = Elements.Box("toast", new StatusIcon { Shape = icon }, new Label(text));
            toast.pickingMode = PickingMode.Ignore;
            _container.Add(toast);
            _shown.Enqueue((toast, Time.unscaledTime + ShownS));
            if (_shown.Count > Most)
                _shown.Dequeue().Element.RemoveFromHierarchy();
        }

        public void Render()
        {
            while (_shown.Count > 0 && _shown.Peek().Until < Time.unscaledTime)
                _shown.Dequeue().Element.RemoveFromHierarchy();
        }
    }
}
