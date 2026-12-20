using System.Collections.Generic;
using System.Linq;
using Factory.App;
using UnityEngine;

namespace Factory.Editor
{
    /// <summary>Everything that isn't one of the ten assets.</summary>
    sealed partial class PrefabWorkshop
    {
        public EngineerView Engineer() => Make<EngineerView>("Engineer", root =>
        {
            const float hip = 0.88f;
            var vest = new List<Transform>();
            Transform Leg(float x)
            {
                var leg = Shapes.Empty(x < 0 ? "Left leg" : "Right leg", root, new Vector3(x, hip, 0));
                Shapes.Box("Trouser", leg, new Vector3(0, -0.4f, 0), new Vector3(0.14f, 0.8f, 0.16f),
                    _look.Trousers);
                Shapes.Box("Shoe", leg, new Vector3(0, -0.84f, 0.05f),
                    new Vector3(0.15f, 0.08f, 0.28f), _look.Dark);
                return leg;
            }
            var leftLeg = Leg(-0.1f);
            var rightLeg = Leg(0.1f);
            var body = Shapes.Empty("Body", root, new Vector3(0, hip, 0));
            vest.Add(Shapes.Box("Vest", body, new Vector3(0, 0.3f, 0),
                new Vector3(0.42f, 0.56f, 0.25f), _look.Vest));
            Shapes.Box("Reflector", body, new Vector3(0, 0.2f, 0), new Vector3(0.43f, 0.05f, 0.26f),
                _look.Bright);
            Shapes.Ball("Head", body, new Vector3(0, 0.73f, 0.01f), 0.23f, _look.Skin);
            Shapes.Ball("Helmet", body, new Vector3(0, 0.79f, 0), 0.27f, _look.Helmet)
                .localScale = new Vector3(0.27f, 0.2f, 0.29f);
            Transform Arm(float x)
            {
                var arm = Shapes.Empty(
                    x < 0 ? "Left arm" : "Right arm", body, new Vector3(x, 0.53f, 0));
                vest.Add(Shapes.Box("Sleeve", arm, new Vector3(0, -0.13f, 0),
                    new Vector3(0.11f, 0.3f, 0.13f), _look.Vest));
                Shapes.Box("Forearm", arm, new Vector3(0, -0.4f, 0), new Vector3(0.09f, 0.26f, 0.1f),
                    _look.Trousers);
                Shapes.Ball("Hand", arm, new Vector3(0, -0.57f, 0), 0.1f, _look.Skin);
                return arm;
            }
            var leftArm = Arm(-0.28f);
            var rightArm = Arm(0.28f);
            var tablet = Shapes.Box("Tablet", leftArm, new Vector3(0.13f, -0.6f, 0.04f),
                new Vector3(0.32f, 0.02f, 0.22f), _look.Progress);
            tablet.localRotation = Quaternion.Euler(60, 0, 0);
            var wrench = Shapes.Empty("Wrench", rightArm, new Vector3(0, -0.6f, 0.1f));
            Shapes.Box("Handle", wrench, new Vector3(0, 0, 0.1f), new Vector3(0.05f, 0.03f, 0.36f),
                _look.Bright);
            Shapes.Box("Jaw", wrench, new Vector3(0, 0, 0.31f), new Vector3(0.14f, 0.04f, 0.1f),
                _look.Bright);
            tablet.gameObject.SetActive(false);
            wrench.gameObject.SetActive(false);

            root.gameObject.AddComponent<EngineerView>().Wire(
                body, leftLeg, rightLeg, leftArm, rightArm, tablet.gameObject, wrench.gameObject,
                vest.Select(part => part.GetComponent<Renderer>()).ToArray(),
                Shapes.Empty("Label", root, new Vector3(0, 2.05f, 0)));
        });

        public WorkpieceView Workpiece() => Make<WorkpieceView>("Workpiece", root =>
        {
            var raw = Shapes.Empty("Raw", root);
            Shapes.Box("Billet", raw, new Vector3(0, 0.08f, 0), new Vector3(0.32f, 0.16f, 0.32f),
                _look.RawSteel);
            var machined = Shapes.Empty("Machined", root);
            Shapes.Shape("Hub", machined, Vector3.zero, _hub, _look.Bright);
            var assembled = Shapes.Empty("Assembled", root);
            Shapes.Shape("Hub", assembled, Vector3.zero, _hub, _look.Bright);
            Shapes.Shape("Cover", assembled, new Vector3(0, 0.16f, 0), _cover, _look.Cover);
            for (var i = 0; i < 4; i++)
            {
                var angle = (i + 0.5f) * Mathf.PI / 2;
                Shapes.Cylinder("Bolt", assembled,
                    new Vector3(Mathf.Sin(angle) * 0.138f, 0.075f, Mathf.Cos(angle) * 0.138f),
                    0.035f, 0.03f, _look.Dark);
            }
            machined.gameObject.SetActive(false);
            assembled.gameObject.SetActive(false);
            root.gameObject.AddComponent<WorkpieceView>().Wire(
                raw.gameObject, machined.gameObject, assembled.gameObject);
        });

        public AreaView Area() => Make<AreaView>("Area", root =>
        {
            var surface = Shapes.Box("Surface", root, new Vector3(0, 0.005f, 0),
                new Vector3(1, 0.01f, 1), _look.Area);
            var lines = new[] { "North", "South", "West", "East" }.Select(side => Shapes.Box(
                side, root, new Vector3(0, 0.01f, 0), new Vector3(1, 0.02f, 1),
                _look.Marking)).ToArray();
            root.gameObject.AddComponent<AreaView>().Wire(surface, lines);
        });

        public FinishedGoodsView FinishedGoods() => Make<FinishedGoodsView>("Finished goods", root =>
        {
            var pallet = Shapes.Empty("Pallet", root);
            for (var i = 0; i < 5; i++)
                Shapes.Box("Board", pallet, new Vector3(0, 0.13f, 0.5f * (i - 2)),
                    new Vector3(1.75f, 0.05f, 0.34f), _look.Wood);
            foreach (var x in new[] { -0.75f, 0, 0.75f })
                Shapes.Box("Runner", pallet, new Vector3(x, 0.055f, 0),
                    new Vector3(0.12f, 0.11f, 2.3f), _look.Wood);
            var box = Shapes.Empty("Box", root);
            Shapes.Box("Carton", box, new Vector3(0, 0.175f, 0), new Vector3(0.5f, 0.35f, 0.5f),
                _look.Carton);
            Shapes.Box("Tape", box, new Vector3(0, 0.176f, 0), new Vector3(0.07f, 0.352f, 0.502f),
                _look.Cover);
            pallet.gameObject.SetActive(false);
            box.gameObject.SetActive(false);
            root.gameObject.AddComponent<FinishedGoodsView>().Wire(pallet.gameObject, box.gameObject);
        });

        public GameObject RawRack() => Make("Raw rack", root =>
        {
            Shapes.Box("Table", root, new Vector3(0.07f, 0.46f, 0), new Vector3(3.0f, 0.08f, 2.6f),
                _look.Metal);
            foreach (var x in new[] { -1.3f, 1.45f })
                foreach (var z in new[] { -1.15f, 1.15f })
                    Shapes.Box("Leg", root, new Vector3(x, 0.21f, z), new Vector3(0.1f, 0.42f, 0.1f),
                        _look.Dark);
            for (var slot = 0; slot < 12; slot++)
                Shapes.Box("Place", root, Slots.Raw(Vector3.zero, slot) + Vector3.down * 0.005f,
                    new Vector3(0.46f, 0.02f, 0.46f), _look.Dark);
            foreach (var z in new[] { -1.4f, 1.4f })
                Shapes.Box("Gantry post", root, new Vector3(0.75f, 1.85f, z),
                    new Vector3(0.1f, 3.7f, 0.1f), _look.Marking);
            Shapes.Box("Gantry beam", root, new Vector3(0.75f, 3.68f, 0),
                new Vector3(0.12f, 0.12f, 2.9f), _look.Marking);
        });

        public GameObject MaintenanceRoom() => Make("Maintenance room", root =>
        {
            const float w = 10;
            const float d = 4;
            const float h = 2.2f;
            Shapes.Box("Back wall", root, new Vector3(0, h / 2, d / 2), new Vector3(w, h, 0.12f),
                _look.Wall);
            foreach (var x in new[] { -w / 2, w / 2 })
                Shapes.Box("Side wall", root, new Vector3(x, h / 2, 0), new Vector3(0.12f, h, d),
                    _look.Wall);
            Shapes.Box("Workbench", root, new Vector3(-3.1f, 0.87f, 1.45f),
                new Vector3(2.8f, 0.08f, 0.75f), _look.Wood);
            foreach (var x in new[] { -4.4f, -1.8f })
                Shapes.Box("Bench leg", root, new Vector3(x, 0.42f, 1.45f),
                    new Vector3(0.08f, 0.84f, 0.7f), _look.Dark);
            Shapes.Box("Tool board", root, new Vector3(-3.1f, 1.6f, 1.9f),
                new Vector3(2.4f, 0.8f, 0.04f), _look.Blue);
            for (var i = 0; i < 6; i++)
                Shapes.Box("Tool", root, new Vector3(-4.05f + 0.38f * i, 1.6f, 1.86f),
                    new Vector3(0.06f, 0.3f + 0.06f * (i % 3), 0.03f), _look.Bright);
            for (var i = 0; i < 3; i++)
            {
                Shapes.Box("Locker", root, new Vector3(2.4f + 0.85f * i, 0.95f, 1.6f),
                    new Vector3(0.78f, 1.9f, 0.55f), _look.Blue);
                Shapes.Box("Locker handle", root, new Vector3(2.65f + 0.85f * i, 1.0f, 1.31f),
                    new Vector3(0.05f, 0.25f, 0.03f), _look.Bright);
            }
            Shapes.Box("Spare parts", root, new Vector3(0.6f, 0.3f, 1.5f),
                new Vector3(1.0f, 0.6f, 0.6f), _look.Carton);
        });

        /// <summary>One metre of the powered track to the robots.</summary>
        public GameObject Track() => Make("Track", root =>
        {
            foreach (var z in new[] { -0.28f, 0.28f })
                Shapes.Box("Side", root, new Vector3(0, Top - 0.05f, z),
                    new Vector3(1, 0.14f, 0.04f), _look.Blue);
            for (var i = 0; i < 6; i++)
                Shapes.Roller("Roller", root, new Vector3(-0.5f + (i + 0.5f) / 6, Top - 0.035f, 0),
                    0.07f, 0.52f, _look.Metal);
            Shapes.Box("Leg", root, new Vector3(0, Top / 2 - 0.06f, 0),
                new Vector3(0.06f, Top - 0.12f, 0.36f), _look.Dark);
        });
    }
}
