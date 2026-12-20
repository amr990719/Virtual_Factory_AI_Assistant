using System;
using System.Collections.Generic;
using System.Linq;
using Factory.Contract;

namespace Factory.Client
{
    /// <summary>
    /// Positions for a node-link diagram: the asset in the middle, its neighbours around it, and what
    /// is only connected to them further out, close to their neighbour. Same input, same picture.
    /// </summary>
    public static class RadialLayout
    {
        /// <summary>Neighbours of the same kind stand together, in this order from the top.</summary>
        static readonly string[] Order =
        {
            "Machine", "Area", "Factory", "Engineer", "Sensor", "Component", "FailureMode",
            "WorkOrder", "Alert", "ControlAction", "MachineState",
        };

        const int MostInOneRing = 9; // with more, every second node moves outwards
        const double Inner = 0.5;
        const double InnerNear = 0.42;
        const double InnerFar = 0.7;
        const double Outer = 1.0;

        /// <returns>x to the right and y down by node ID, inside the unit circle.</returns>
        public static Dictionary<string, (double X, double Y)> Place(
            IReadOnlyList<GraphNode> nodes, IReadOnlyList<GraphEdge> edges, string centreId)
        {
            var places = new Dictionary<string, (double, double)> { [centreId] = (0, 0) };
            var angles = new Dictionary<string, double>();
            var linked = new Dictionary<string, List<string>>();
            void Link(string from, string to)
            {
                if (!linked.TryGetValue(from, out var others))
                    linked[from] = others = new List<string>();
                others.Add(to);
            }
            foreach (var edge in edges)
            {
                Link(edge.Source, edge.Target);
                Link(edge.Target, edge.Source);
            }
            var near = linked.TryGetValue(centreId, out var neighbours)
                ? new HashSet<string>(neighbours)
                : new HashSet<string>();
            var ring = nodes.Where(n => near.Contains(n.NodeId) && n.NodeId != centreId)
                .OrderBy(n => Rank(n.Label)).ThenBy(n => n.NodeId, StringComparer.Ordinal).ToList();
            for (var i = 0; i < ring.Count; i++)
            {
                var angle = 2 * Math.PI * i / ring.Count;
                var radius = ring.Count <= MostInOneRing ? Inner : i % 2 == 0 ? InnerNear : InnerFar;
                angles[ring[i].NodeId] = angle;
                places[ring[i].NodeId] = At(angle, radius);
            }

            var rest = nodes.Where(n => !places.ContainsKey(n.NodeId))
                .Select(n => (n.NodeId, Angle: Towards(n.NodeId, linked, angles)))
                .OrderBy(n => n.Angle).ThenBy(n => n.NodeId, StringComparer.Ordinal).ToList();
            // Push them apart, then back so that they stay centred on where they wanted to be.
            var gap = Math.Min(0.45, 2 * Math.PI / Math.Max(1, rest.Count));
            var placed = new double[rest.Count];
            for (var i = 0; i < rest.Count; i++)
                placed[i] = i == 0 ? rest[i].Angle : Math.Max(rest[i].Angle, placed[i - 1] + gap);
            var shift = rest.Count == 0 ? 0 : placed.Select((angle, i) => angle - rest[i].Angle).Average();
            for (var i = 0; i < rest.Count; i++)
                places[rest[i].NodeId] = At(placed[i] - shift, Outer);
            return places;
        }

        static int Rank(string label)
        {
            var rank = Array.IndexOf(Order, label);
            return rank < 0 ? Order.Length : rank;
        }

        static (double, double) At(double angle, double radius) =>
            (Math.Sin(angle) * radius, -Math.Cos(angle) * radius);

        /// <summary>The mean direction of the placed neighbours.</summary>
        static double Towards(string id, Dictionary<string, List<string>> linked,
            Dictionary<string, double> angles)
        {
            double x = 0, y = 0;
            if (linked.TryGetValue(id, out var others))
                foreach (var other in others)
                    if (angles.TryGetValue(other, out var angle))
                    {
                        x += Math.Sin(angle);
                        y += Math.Cos(angle);
                    }
            var towards = Math.Atan2(x, y);
            return towards < 0 ? towards + 2 * Math.PI : towards;
        }
    }
}
