using Factory.Contract;
using UnityEngine;

namespace Factory.App
{
    public enum Lamp { None, Green, Amber, Red, Blue }

    /// <summary>The signal tower on a machine. The label next to it says the same in words.</summary>
    public sealed class StackLight : MonoBehaviour
    {
        // In the order of the enum, without None.
        static readonly Color[] Colours =
        {
            new(0.04f, 0.80f, 0.14f),
            new(1.00f, 0.62f, 0.05f),
            new(1.00f, 0.12f, 0.08f),
            new(0.15f, 0.50f, 1.00f),
        };

        [SerializeField] Renderer[] lamps;

        MaterialPropertyBlock _block;

        /// <summary>The lamp that is lit.</summary>
        public Lamp Lit { get; private set; }

        internal void Wire(Renderer[] lampRenderers) => lamps = lampRenderers;

        /// <summary>Red is stopped or critical, amber waits or needs attention, green runs.</summary>
        public static Lamp LampFor(OperatingState state, Health health)
        {
            if (state == OperatingState.Maintenance)
                return Lamp.Blue;
            if (state == OperatingState.Stopped)
                return Lamp.Red;
            switch (health)
            {
                case Health.Critical:
                    return Lamp.Red;
                case Health.Warning:
                case Health.Advisory:
                case Health.Unknown:
                    return Lamp.Amber;
            }
            return state switch
            {
                OperatingState.Running => Lamp.Green,
                OperatingState.Unknown => Lamp.None,
                _ => Lamp.Amber,
            };
        }

        public void Show(OperatingState state, Health health)
        {
            var lit = LampFor(state, health);
            if (_block != null && lit == Lit)
                return;
            _block ??= new MaterialPropertyBlock();
            Lit = lit;
            for (var i = 0; i < lamps.Length; i++)
            {
                var on = i == (int)lit - 1;
                _block.SetColor(ShaderIds.BaseColor, Colours[i] * (on ? 0.6f : 0.16f));
                _block.SetColor(ShaderIds.EmissionColor, on ? Colours[i] * 0.8f : Color.black);
                lamps[i].SetPropertyBlock(_block);
            }
        }
    }

    static class ShaderIds
    {
        public static readonly int BaseColor = Shader.PropertyToID("_BaseColor");
        public static readonly int EmissionColor = Shader.PropertyToID("_EmissionColor");
        public static readonly int BaseMapOffset = Shader.PropertyToID("_BaseMap_ST");
    }
}
