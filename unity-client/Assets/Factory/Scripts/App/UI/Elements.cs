using System;
using UnityEngine.UIElements;

namespace Factory.App
{
    static class Elements
    {
        /// <summary>The named element. A missing one is a mistake in the UXML, so fail at once.</summary>
        public static T Need<T>(this VisualElement root, string name) where T : VisualElement =>
            root.Q<T>(name) ?? throw new InvalidOperationException(
                $"The dashboard has no {typeof(T).Name} named {name}");

        public static void ShowIf(this VisualElement element, bool visible) =>
            element.EnableInClassList("hidden", !visible);

        public static bool IsShown(this VisualElement element) => !element.ClassListContains("hidden");

        public static Label Text(string style, string text = "")
        {
            var label = new Label(text);
            label.AddToClassList(style);
            return label;
        }

        public static VisualElement Box(string style, params VisualElement[] children)
        {
            var box = new VisualElement();
            box.AddToClassList(style);
            foreach (var child in children)
                box.Add(child);
            return box;
        }
    }
}
