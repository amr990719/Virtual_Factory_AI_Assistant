using Factory.Contract;
using UnityEngine;

namespace Factory.App
{
    /// <summary>
    /// The contract's floor (x east, y north, metres) in Unity's space (x east, y up, z north).
    /// Heights aren't part of the contract: they are chosen here.
    /// </summary>
    public static class FloorSpace
    {
        /// <summary>Top of the belts, roller tracks and benches, where a part stands.</summary>
        public const float WorkHeight = 0.85f;

        /// <summary>Where parts hang while the gantry carries them to a CNC.</summary>
        public const float GantryHeight = 2.95f;

        public static Vector3 World(double x, double y, float height = 0) =>
            new((float)x, height, (float)y);

        public static Vector3 World(Position position, float height = 0) =>
            World(position.X, position.Y, height);

        /// <summary>Clockwise from above with 0 facing north, which is Unity's rotation around Y.</summary>
        public static Quaternion Heading(double degrees) => Quaternion.Euler(0, (float)degrees, 0);
    }
}
