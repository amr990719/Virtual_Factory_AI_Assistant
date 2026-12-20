using System;
using System.Collections.Generic;
using System.Linq;
using Factory.App;
using UnityEditor;
using UnityEngine;
using Object = UnityEngine.Object;

namespace Factory.Editor
{
    /// <summary>
    /// Builds the prefabs from simple shapes. Everything that moves is a transform of its own below
    /// the view component, so detailed models can replace the shapes and keep the behaviour.
    /// Local +z is north. The camera looks north too, so it sees the -z side.
    /// </summary>
    sealed partial class PrefabWorkshop
    {
        const string Folder = "Assets/Factory/Content/Prefabs/";
        const string MeshFolder = "Assets/Factory/Content/Meshes/";
        const float Top = FloorSpace.WorkHeight;

        readonly Palette _look;
        readonly Mesh _hub;
        readonly Mesh _cover;

        public PrefabWorkshop(Palette look)
        {
            _look = look;
            _hub = Keep(Shapes.Turned("Hub", 24,
                (0.17f, 0), (0.17f, 0.06f), (0.1f, 0.06f), (0.1f, 0.16f), (0.055f, 0.16f),
                (0.055f, 0.05f), (0, 0.05f)));
            _cover = Keep(Shapes.Turned("Cover", 24,
                (0.125f, 0), (0.125f, 0.07f), (0.1f, 0.1f), (0, 0.1f)));
        }

        static Mesh Keep(Mesh mesh)
        {
            var path = $"{MeshFolder}{mesh.name}.asset";
            var kept = AssetDatabase.LoadAssetAtPath<Mesh>(path);
            if (kept == null)
            {
                AssetDatabase.CreateAsset(mesh, path);
                return mesh;
            }
            kept.Clear();
            kept.SetVertices(mesh.vertices);
            kept.SetTriangles(mesh.triangles, 0);
            kept.RecalculateNormals();
            kept.RecalculateBounds();
            EditorUtility.SetDirty(kept);
            return kept;
        }

        static GameObject Make(string name, Action<Transform> build)
        {
            var root = new GameObject(name);
            try
            {
                build(root.transform);
                return PrefabUtility.SaveAsPrefabAsset(root, $"{Folder}{name}.prefab");
            }
            finally
            {
                Object.DestroyImmediate(root);
            }
        }

        static T Make<T>(string name, Action<Transform> build) where T : MonoBehaviour =>
            Make(name, build).GetComponent<T>();

        // --- Parts of several prefabs ---------------------------------------------------------

        StackLight Light(Transform parent, Vector3 foot, float height)
        {
            var tower = Shapes.Empty("Stack light", parent, foot);
            Shapes.Cylinder("Pole", tower, new Vector3(0, height / 2, 0), 0.05f, height, _look.Metal);
            var names = new[] { "Green", "Amber", "Red", "Blue" };
            var lamps = names.Select((name, i) => Shapes.Cylinder(name, tower,
                    new Vector3(0, height + 0.07f + 0.135f * i, 0), 0.15f, 0.12f, _look.Lamp)
                .GetComponent<Renderer>()).ToArray();
            var light = tower.gameObject.AddComponent<StackLight>();
            light.Wire(lamps);
            return light;
        }

        GameObject Ring(Transform parent, float width, float depth)
        {
            const float line = 0.07f;
            var ring = Shapes.Empty("Selection", parent);
            foreach (var side in new[] { -1, 1 })
            {
                Shapes.Box("Edge", ring, new Vector3(0, 0.04f, side * depth / 2),
                    new Vector3(width + line, 0.04f, line), _look.Selection);
                Shapes.Box("Edge", ring, new Vector3(side * width / 2, 0.04f, 0),
                    new Vector3(line, 0.04f, depth), _look.Selection);
            }
            return ring.gameObject;
        }

        static void ClickBox(Transform root, Vector3 centre, Vector3 size)
        {
            var box = root.gameObject.AddComponent<BoxCollider>();
            box.center = centre;
            box.size = size;
        }

        /// <summary>A roller track from `from` to `to` along z, with its top at work height.</summary>
        void TrackAlongZ(Transform parent, string name, float from, float to)
        {
            var track = Shapes.Empty(name, parent);
            var length = to - from;
            var middle = (from + to) / 2;
            foreach (var x in new[] { -0.26f, 0.26f })
                Shapes.Box("Side", track, new Vector3(x, Top - 0.05f, middle),
                    new Vector3(0.04f, 0.14f, length), _look.Blue);
            var count = Mathf.Max(2, Mathf.RoundToInt(length / 0.15f));
            for (var i = 0; i < count; i++)
                Shapes.Cylinder("Roller", track,
                        new Vector3(0, Top - 0.035f, from + (i + 0.5f) * length / count), 0.07f,
                        0.48f, _look.Metal)
                    .localRotation = Quaternion.Euler(0, 0, 90);
            foreach (var z in new[] { from + 0.1f, to - 0.1f })
                Shapes.Box("Leg", track, new Vector3(0, Top / 2 - 0.06f, z),
                    new Vector3(0.3f, Top - 0.12f, 0.06f), _look.Dark);
        }

        // --- Machines -------------------------------------------------------------------------

        public CncView Cnc() => Make<CncView>("CNC", root =>
        {
            const float w = 2.3f;
            const float d = 2.0f;
            const float h = 2.1f;
            var housing = new[]
            {
                Shapes.Box("Base", root, new Vector3(0, 0.4f, 0), new Vector3(w, 0.8f, d),
                    _look.Housing),
                Shapes.Box("Left wall", root, new Vector3(-w / 2 + 0.05f, 1.45f, 0),
                    new Vector3(0.1f, 1.3f, d), _look.Housing),
                Shapes.Box("Right wall", root, new Vector3(w / 2 - 0.05f, 1.45f, 0),
                    new Vector3(0.1f, 1.3f, d), _look.Housing),
                Shapes.Box("Back wall", root, new Vector3(0, 1.45f, d / 2 - 0.05f),
                    new Vector3(w, 1.3f, 0.1f), _look.Housing),
            };
            Shapes.Box("Header", root, new Vector3(0, h + 0.06f, -d / 2 + 0.06f),
                new Vector3(w, 0.22f, 0.12f), _look.Blue);
            Shapes.Box("Plinth", root, new Vector3(0, 0.05f, 0),
                new Vector3(w + 0.06f, 0.1f, d + 0.06f), _look.Dark);
            foreach (var x in new[] { -0.85f, 0.85f })
                Shapes.Box("Window", root, new Vector3(x, 1.43f, -d / 2 + 0.05f),
                    new Vector3(0.6f, 1.25f, 0.03f), _look.Glass);
            foreach (var x in new[] { -0.53f, 0.53f })
                Shapes.Box("Frame", root, new Vector3(x, 1.43f, -d / 2 + 0.05f),
                    new Vector3(0.05f, 1.28f, 0.06f), _look.Dark);

            var door = Shapes.Empty("Door", root, new Vector3(0, 1.43f, -d / 2 - 0.02f));
            Shapes.Box("Pane", door, Vector3.zero, new Vector3(1.0f, 1.2f, 0.03f), _look.Glass);
            foreach (var x in new[] { -0.48f, 0.48f })
                Shapes.Box("Stile", door, new Vector3(x, 0, 0), new Vector3(0.05f, 1.22f, 0.05f),
                    _look.Blue);
            foreach (var y in new[] { -0.59f, 0.59f })
                Shapes.Box("Rail", door, new Vector3(0, y, 0), new Vector3(1.0f, 0.05f, 0.05f),
                    _look.Blue);

            // The table with the fixture that holds the part.
            Shapes.Box("Table", root, new Vector3(0, 0.89f, 0), new Vector3(1.2f, 0.18f, 0.9f),
                _look.Metal);
            Shapes.Box("Fixture", root, new Vector3(0, 1.0f, 0), new Vector3(0.46f, 0.04f, 0.46f),
                _look.Dark);
            Shapes.Box("Column", root, new Vector3(0, 1.75f, 0.83f), new Vector3(0.5f, 1.6f, 0.2f),
                _look.Dark);

            // The origin of the head is 0.1 m above the tip of the tool.
            var head = Shapes.Empty("Head", root, new Vector3(0, 1.95f, 0.35f));
            Shapes.Box("Body", head, new Vector3(0, 0.36f, 0.12f), new Vector3(0.3f, 0.36f, 0.46f),
                _look.Blue);
            var spindle = Shapes.Empty("Spindle", head);
            Shapes.Cylinder("Collar", spindle, new Vector3(0, 0.12f, 0), 0.17f, 0.14f, _look.Bright);
            Shapes.Box("Mark", spindle, new Vector3(0.07f, 0.12f, 0),
                new Vector3(0.06f, 0.1f, 0.05f), _look.Robot);
            Shapes.Box("Cutter", spindle, new Vector3(0, -0.02f, 0),
                new Vector3(0.07f, 0.16f, 0.03f), _look.Bright);
            Shapes.Cylinder("Nozzle", head, new Vector3(0.2f, 0.1f, 0.02f), 0.04f, 0.2f, _look.Metal);

            var drops = Shapes.Empty("Coolant", root);
            var droplets = Enumerable.Range(1, 16).Select(i =>
            {
                var drop = Shapes.Ball($"Drop {i}", drops, Vector3.zero, 0.05f, _look.Coolant);
                drop.gameObject.SetActive(false);
                return drop;
            }).ToArray();

            Shapes.Box("Progress background", root, new Vector3(0, h + 0.06f, -d / 2 - 0.01f),
                new Vector3(1.94f, 0.12f, 0.02f), _look.Dark);
            var progress = Shapes.Empty(
                "Progress", root, new Vector3(-0.94f, h + 0.06f, -d / 2 - 0.025f));
            Shapes.Box("Bar", progress, new Vector3(0.94f, 0, 0), new Vector3(1.88f, 0.07f, 0.02f),
                _look.Progress);

            // The hatch and the operator's panel, on the side where the engineer works.
            Shapes.Box("Hatch", root, new Vector3(0, 0.55f, d / 2 + 0.01f),
                new Vector3(1.0f, 0.7f, 0.03f), _look.Blue);
            Shapes.Box("Panel", root, new Vector3(0.75f, 1.35f, d / 2 + 0.06f),
                new Vector3(0.45f, 0.35f, 0.1f), _look.Dark);
            Shapes.Box("Screen", root, new Vector3(0.75f, 1.38f, d / 2 + 0.115f),
                new Vector3(0.36f, 0.22f, 0.01f), _look.Progress);

            TrackAlongZ(root, "Chute", -3.62f, -d / 2 + 0.06f);

            // The gantry's bridge over this machine, and the machine's own lane on it.
            foreach (var z in new[] { -1.12f, 1.12f })
                Shapes.Box("Gantry post", root, new Vector3(1.32f, 1.85f, z),
                    new Vector3(0.1f, 3.7f, 0.1f), _look.Marking);
            Shapes.Box("Gantry beam", root, new Vector3(1.32f, 3.68f, 0),
                new Vector3(0.12f, 0.12f, 2.34f), _look.Marking);
            var lane = Shapes.Empty("Lane", root, new Vector3(0, 3.56f, 0));
            Shapes.Box("Rail", lane, Vector3.zero, new Vector3(1, 0.07f, 0.06f), _look.Metal);
            var carriage = Shapes.Empty("Carriage", root, new Vector3(0, 3.4f, 0));
            Shapes.Box("Trolley", carriage, new Vector3(0, 0.05f, 0),
                new Vector3(0.34f, 0.12f, 0.22f), _look.Robot);
            var cable = Shapes.Empty("Cable", carriage);
            Shapes.Box("Rope", cable, new Vector3(0, -0.5f, 0), new Vector3(0.025f, 1, 0.025f),
                _look.Dark);

            var light = Light(root, new Vector3(-w / 2 + 0.12f, h, -d / 2 + 0.2f), 0.18f);
            ClickBox(root, new Vector3(0, 1.1f, -0.2f), new Vector3(w, 2.2f, d + 0.4f));
            var view = root.gameObject.AddComponent<CncView>();
            view.Wire(Shapes.Empty("Label", root, new Vector3(0, 2.75f, -0.9f)),
                Ring(root, 2.6f, 2.35f), light);
            view.Wire(head, spindle, door, progress, carriage, cable, lane,
                housing.Select(part => part.GetComponent<Renderer>()).ToArray(), droplets);
        });

        public RobotView Robot() => Make<RobotView>("Robot", root =>
        {
            void Joint(string name, Transform parent, float width, float diameter) =>
                Shapes.Cylinder(name, parent, Vector3.zero, diameter, width, _look.Dark)
                    .localRotation = Quaternion.Euler(0, 0, 90);

            Shapes.Cylinder("Pedestal", root, new Vector3(0, 0.22f, 0), 0.62f, 0.44f, _look.Dark);
            var yaw = Shapes.Empty("Yaw", root, new Vector3(0, 0.45f, 0));
            Shapes.Cylinder("Turntable", yaw, new Vector3(0, 0.08f, 0), 0.52f, 0.16f, _look.Robot);
            foreach (var x in new[] { -0.17f, 0.17f })
                Shapes.Box("Cheek", yaw, new Vector3(x, 0.32f, 0), new Vector3(0.08f, 0.44f, 0.28f),
                    _look.Robot);

            var shoulder = Shapes.Empty("Shoulder", yaw, new Vector3(0, 0.45f, 0));
            Joint("Shoulder axle", shoulder, 0.46f, 0.26f);
            Shapes.Box("Upper arm", shoulder, new Vector3(0, RobotView.UpperArm / 2, 0),
                new Vector3(0.18f, RobotView.UpperArm, 0.2f), _look.Robot);
            var elbow = Shapes.Empty("Elbow", shoulder, new Vector3(0, RobotView.UpperArm, 0));
            Joint("Elbow axle", elbow, 0.3f, 0.24f);
            Shapes.Box("Forearm", elbow, new Vector3(0, RobotView.Forearm / 2, 0),
                new Vector3(0.14f, RobotView.Forearm, 0.15f), _look.Robot);
            var wrist = Shapes.Empty("Wrist", elbow, new Vector3(0, RobotView.Forearm, 0));
            Joint("Wrist axle", wrist, 0.22f, 0.17f);
            // From the wrist the hand points along +y, and the joints turn that straight down.
            Shapes.Cylinder("Flange", wrist, new Vector3(0, 0.17f, 0), 0.13f, 0.2f, _look.Dark);
            Shapes.Box("Hand", wrist, new Vector3(0, 0.31f, 0), new Vector3(0.6f, 0.09f, 0.14f),
                _look.Metal);
            var fingers = new[] { -1, 1 }.Select(side =>
            {
                var finger = Shapes.Empty(side < 0 ? "Left finger" : "Right finger", wrist,
                    new Vector3(side * 0.27f, 0.47f, 0));
                Shapes.Box("Jaw", finger, Vector3.zero, new Vector3(0.05f, 0.27f, 0.11f), _look.Dark);
                return finger;
            }).ToArray();

            // Where it picks, works and places. RobotMotion has the same points.
            TrackAlongZ(root, "Infeed", -1.36f, -0.76f);
            TrackAlongZ(root, "Outfeed", 0.95f, 2.03f);
            Shapes.Box("Bench", root, RobotMotion.BenchPoint + Vector3.down * 0.04f,
                new Vector3(0.62f, 0.08f, 0.62f), _look.Metal);
            Shapes.Box("Bench foot", root, new Vector3(RobotMotion.BenchPoint.x, 0.4f, 0),
                new Vector3(0.4f, 0.8f, 0.4f), _look.Blue);

            var light = Light(root, new Vector3(-0.72f, 0, -0.35f), 1.15f);
            ClickBox(root, new Vector3(0.15f, 1.0f, 0), new Vector3(1.9f, 2.0f, 1.9f));
            var view = root.gameObject.AddComponent<RobotView>();
            view.Wire(Shapes.Empty("Label", root, new Vector3(0, 2.75f, 0)),
                Ring(root, 2.4f, 2.2f), light);
            view.Wire(yaw, shoulder, elbow, wrist, fingers[0], fingers[1]);
        });

        public ConveyorView Conveyor() => Make<ConveyorView>("Conveyor", root =>
        {
            // One metre long. The view stretches it to the length in the layout.
            const float thickness = 0.24f;
            const float middle = Top - thickness / 2;
            var belt = Shapes.Box("Belt", root, new Vector3(0, middle, 0),
                new Vector3(1, thickness, ConveyorView.Width), _look.Belt);
            var rails = new[] { -1, 1 }.Select(side => Shapes.Box(
                side < 0 ? "South rail" : "North rail", root,
                new Vector3(0, middle + 0.02f, side * (ConveyorView.Width / 2 + 0.04f)),
                new Vector3(1, 0.26f, 0.05f), _look.Blue)).ToArray();
            var drums = new[] { "First drum", "Last drum" }.Select(name => Shapes.Roller(
                name, root, new Vector3(0, middle, 0), thickness, ConveyorView.Width - 0.02f,
                _look.Belt)).ToArray();
            var motor = Shapes.Empty("Motor", root);
            Shapes.Box("Gearbox", motor, new Vector3(0, middle - 0.05f, 0.56f),
                new Vector3(0.34f, 0.32f, 0.26f), _look.Dark);
            Shapes.Roller("Drive", motor, new Vector3(0, middle - 0.05f, 0.86f), 0.24f, 0.36f,
                _look.Robot);
            var legs = Shapes.Empty("Legs", root);
            foreach (var z in new[] { -0.33f, 0.33f })
                Shapes.Box("Leg", legs, new Vector3(0, 0.31f, z), new Vector3(0.08f, 0.62f, 0.08f),
                    _look.Dark);
            Shapes.Box("Brace", legs, new Vector3(0, 0.25f, 0), new Vector3(0.05f, 0.05f, 0.6f),
                _look.Dark);

            // A child of the belt, so that it gets the belt's length.
            var ring = Shapes.Empty("Selection", belt);
            const float ground = -middle / thickness + 0.15f;
            foreach (var side in new[] { -1, 1 })
            {
                Shapes.Box("Edge", ring, new Vector3(0, ground, side * 0.95f),
                    new Vector3(1.01f, 0.15f, 0.1f), _look.Selection);
                Shapes.Box("Edge", ring, new Vector3(side * 0.505f, ground, 0),
                    new Vector3(0.005f, 0.15f, 1.9f), _look.Selection);
            }

            var light = Light(root, new Vector3(0, 0, -0.5f), 1.2f);
            var box = root.gameObject.AddComponent<BoxCollider>();
            var view = root.gameObject.AddComponent<ConveyorView>();
            // It goes with the motor to the end of the belt, where nothing else is in the way.
            view.Wire(Shapes.Empty("Label", motor, new Vector3(0, 1.0f, 0)),
                ring.gameObject, light);
            view.Wire(belt, rails[0], rails[1], drums[0], drums[1], motor, legs.gameObject, box);
        });
    }
}
