using Factory.Client;
using UnityEngine;

namespace Factory.App
{
    /// <summary>
    /// A CNC's motion as a function of its committed phase and progress. Local space: the operator's
    /// side is +z (north), the chute to the conveyor -z.
    /// </summary>
    public static class CncMotion
    {
        public static readonly Vector3 Fixture = new(0, 1.02f, 0);
        static readonly Vector3 Parked = new(0, 1.95f, 0.35f);
        const float ToolOnPart = 1.28f; // tool holder height when the tip touches the part
        const float Half = 0.15f; // of the area that is machined
        const int Passes = 6;

        /// <summary>Where the tool holder is. `cutting` says whether the tool touches the part.</summary>
        public static Vector3 Tool(CyclePoint cycle, out bool cutting)
        {
            cutting = false;
            var p = (float)cycle.Progress;
            switch (cycle.Phase)
            {
                case "ROUGH":
                    cutting = p is > 0.06f and < 0.94f;
                    return Plunge(p, Zigzag(Mathf.InverseLerp(0.06f, 0.94f, p)));
                case "FINISH":
                    cutting = p is > 0.06f and < 0.94f;
                    return Plunge(p, Contour(Mathf.InverseLerp(0.06f, 0.94f, p)));
                default:
                    return Parked;
            }
        }

        static Vector3 Plunge(float p, Vector2 target)
        {
            var working = new Vector3(target.x, ToolOnPart, target.y);
            var depth = Mathf.Min(Mathf.InverseLerp(0, 0.06f, p), Mathf.InverseLerp(1, 0.94f, p));
            return Vector3.Lerp(Parked, working, Mathf.SmoothStep(0, 1, depth));
        }

        static Vector2 Zigzag(float p)
        {
            var pass = Mathf.Min((int)(p * Passes), Passes - 1);
            var within = p * Passes - pass;
            // The last tenth of a pass moves sideways to the next one.
            var along = Mathf.InverseLerp(0, 0.9f, within);
            var aside = pass < Passes - 1 ? Mathf.InverseLerp(0.9f, 1, within) : 0;
            if (pass % 2 == 1)
                along = 1 - along;
            return new Vector2(Mathf.Lerp(-Half, Half, along),
                Mathf.Lerp(-Half, Half, (pass + aside) / (Passes - 1)));
        }

        static Vector2 Contour(float p)
        {
            var angle = p * 3 * 2 * Mathf.PI;
            return new Vector2(Mathf.Cos(angle), Mathf.Sin(angle)) * (Half * 0.8f);
        }

        /// <summary>The sliding door is open while a part comes in or goes out.</summary>
        public static float DoorOpening(CyclePoint cycle) => cycle.Phase switch
        {
            "UNLOAD" => Mathf.SmoothStep(0, 1, (float)cycle.Progress * 5),
            "ROUGH" => 1 - Mathf.SmoothStep(0, 1, (float)cycle.Progress * 20),
            "LOAD" => 1,
            _ => cycle.Active ? 0 : 1,
        };

        /// <summary>LOAD: from the raw rack along the machine's gantry lane down to the fixture.</summary>
        public static Vector3 LoadPath(float p, Vector3 rack, Vector3 fixture)
        {
            const float height = FloorSpace.GantryHeight;
            var up = new Vector3(rack.x, height, rack.z);
            var above = new Vector3(fixture.x, height, fixture.z);
            if (p < 0.15f)
                return Vector3.Lerp(rack, up, Mathf.SmoothStep(0, 1, p / 0.15f));
            return p < 0.75f
                ? Vector3.Lerp(up, above, Mathf.SmoothStep(0, 1, (p - 0.15f) / 0.6f))
                : Vector3.Lerp(above, fixture, Mathf.SmoothStep(0, 1, (p - 0.75f) / 0.25f));
        }

        /// <summary>UNLOAD: out through the door onto the chute.</summary>
        public static Vector3 UnloadPath(float p, Vector3 fixture, Vector3 chute) =>
            Vector3.Lerp(fixture, chute, Mathf.SmoothStep(0, 1, Mathf.InverseLerp(0.2f, 1, p)));
    }

    /// <summary>Where the robot's gripper is. Local space of the robot, +z is north.</summary>
    public readonly struct GripperPose
    {
        public GripperPose(Vector3 position, float grip, bool carrying)
        {
            Position = position;
            Grip = grip;
            Carrying = carrying;
        }

        /// <summary>Of the gripped part's bottom, or where it would be.</summary>
        public Vector3 Position { get; }

        /// <summary>0 open, 1 closed.</summary>
        public float Grip { get; }

        public bool Carrying { get; }
    }

    /// <summary>The pick-and-place poses of a robot, and the way between them.</summary>
    public static class RobotMotion
    {
        // Angle clockwise from north, radius, height. The arm swings around its base, so it never
        // passes through itself.
        static readonly Vector3 Home = new(130, 0.75f, 1.45f);
        static readonly Vector3 Pick = new(180, 1.05f, FloorSpace.WorkHeight);
        static readonly Vector3 Bench = new(90, 1.1f, FloorSpace.WorkHeight);
        static readonly Vector3 Place = new(0, 1.25f, FloorSpace.WorkHeight);
        const float Lift = 0.55f;

        public static readonly Vector3 PickPoint = Local(Pick);
        public static readonly Vector3 BenchPoint = Local(Bench);
        public static readonly Vector3 PlacePoint = Local(Place);

        static Vector3 Above(Vector3 pose) => new(pose.x, pose.y, pose.z + Lift);

        static Vector3 Local(Vector3 pose)
        {
            var angle = pose.x * Mathf.Deg2Rad;
            return new Vector3(Mathf.Sin(angle) * pose.y, pose.z, Mathf.Cos(angle) * pose.y);
        }

        public static GripperPose Gripper(CyclePoint cycle)
        {
            var p = (float)cycle.Progress;
            switch (cycle.Phase)
            {
                case "APPROACH":
                    return At(Move(Home, Above(Pick), p), 0, false);
                case "PICK":
                    return At(
                        p < 0.5f
                            ? Move(Above(Pick), Pick, p / 0.4f)
                            : Move(Pick, Above(Pick), (p - 0.6f) / 0.4f),
                        Mathf.InverseLerp(0.4f, 0.6f, p), p >= 0.5f);
                case "TRANSFER":
                    return At(
                        p < 0.7f
                            ? Move(Above(Pick), Above(Bench), p / 0.7f)
                            : Move(Above(Bench), Bench, (p - 0.7f) / 0.3f),
                        1, true);
                case "ASSEMBLE":
                    return At(Assemble(p), 0.5f, false);
                case "PLACE":
                    var position = p < 0.1f ? Bench
                        : p < 0.3f ? Move(Bench, Above(Bench), (p - 0.1f) / 0.2f)
                        : p < 0.75f ? Move(Above(Bench), Above(Place), (p - 0.3f) / 0.45f)
                        : Move(Above(Place), Place, (p - 0.75f) / 0.2f);
                    var held = p is >= 0.05f and <= 0.97f;
                    return At(position, held ? 1 : 0.2f, held);
                case "RETURN":
                    return At(
                        p < 0.3f
                            ? Move(Place, Above(Place), p / 0.3f)
                            : Move(Above(Place), Home, (p - 0.3f) / 0.7f),
                        0, false);
                default:
                    return At(Home, 0, false);
            }
        }

        /// <summary>Works on the four corners of the part on the bench.</summary>
        static Vector3 Assemble(float p)
        {
            const float clear = 0.34f;
            if (p >= 1)
                return Bench;
            var step = p * 4;
            var corner = Mathf.Min((int)step, 3);
            var within = step - corner;
            var dip = Mathf.Sin(Mathf.Clamp01(within * 1.25f) * Mathf.PI);
            var angle = corner is 0 or 3 ? -3f : 3f;
            var radius = corner < 2 ? -0.06f : 0.06f;
            var height = clear - 0.1f * dip;
            // Start and end on the bench pose, so the neighbouring phases join up.
            var edge = Mathf.Clamp01(Mathf.Min(p, 1 - p) / 0.06f);
            return Bench + edge * new Vector3(angle, radius, height);
        }

        static Vector3 Move(Vector3 from, Vector3 to, float p) =>
            Vector3.Lerp(from, to, Mathf.SmoothStep(0, 1, p));

        static GripperPose At(Vector3 pose, float grip, bool carrying) =>
            new(Local(pose), grip, carrying);

        /// <summary>Where the part of the running cycle is, from the infeed lane to the tray.</summary>
        /// <param name="lane">Where the part leaves the assembly buffer, in local space.</param>
        public static Vector3 Part(CyclePoint cycle, Vector3 lane)
        {
            var gripper = Gripper(cycle);
            if (gripper.Carrying)
                return gripper.Position;
            switch (cycle.Phase)
            {
                case "APPROACH":
                    return Lane((float)cycle.Progress, lane);
                case "PICK":
                    return PickPoint;
                case "TRANSFER":
                case "ASSEMBLE":
                    return BenchPoint;
                case "PLACE":
                    return cycle.Progress < 0.5 ? BenchPoint : PlacePoint;
                default:
                    return PlacePoint;
            }
        }

        /// <summary>Along the lane to the robot, then off it onto the pick position.</summary>
        static Vector3 Lane(float p, Vector3 start)
        {
            var junction = new Vector3(PickPoint.x, PickPoint.y, start.z);
            return p < 0.8f
                ? Vector3.Lerp(start, junction, Mathf.SmoothStep(0, 1, p / 0.8f))
                : Vector3.Lerp(junction, PickPoint, Mathf.SmoothStep(0, 1, (p - 0.8f) / 0.2f));
        }
    }

    /// <summary>Joint angles that put the wrist of a two-link arm at a point.</summary>
    public readonly struct ArmAngles
    {
        ArmAngles(float yaw, float shoulder, float elbow)
        {
            Yaw = yaw;
            Shoulder = shoulder;
            Elbow = elbow;
        }

        /// <summary>Of the base, clockwise from +z.</summary>
        public float Yaw { get; }

        /// <summary>Of the upper arm, from vertical, positive leans outwards.</summary>
        public float Shoulder { get; }

        /// <summary>Of the forearm relative to the upper arm.</summary>
        public float Elbow { get; }

        /// <summary>What keeps the gripper pointing straight down.</summary>
        public float Wrist => 180 - Shoulder - Elbow;

        /// <param name="wrist">Target relative to the shoulder joint.</param>
        public static ArmAngles Reach(Vector3 wrist, float upper, float fore)
        {
            var outwards = new Vector2(wrist.x, wrist.z).magnitude;
            var distance = Mathf.Clamp(
                Mathf.Sqrt(outwards * outwards + wrist.y * wrist.y),
                Mathf.Abs(upper - fore) + 0.001f, upper + fore - 0.001f);
            var direction = Mathf.Atan2(outwards, wrist.y);
            var inner = Mathf.Acos(Mathf.Clamp(
                (upper * upper + distance * distance - fore * fore) / (2 * upper * distance),
                -1, 1));
            var knee = Mathf.Acos(Mathf.Clamp(
                (upper * upper + fore * fore - distance * distance) / (2 * upper * fore), -1, 1));
            var yaw = outwards < 0.001f ? 0 : Mathf.Atan2(wrist.x, wrist.z) * Mathf.Rad2Deg;
            return new ArmAngles(
                yaw, (direction - inner) * Mathf.Rad2Deg, 180 - knee * Mathf.Rad2Deg);
        }
    }

    /// <summary>Where parts wait. The contract gives the anchor, the rest is up to the client.</summary>
    public static class Slots
    {
        /// <summary>The raw rack: three rows, the first slots next to the gantry.</summary>
        public static Vector3 Raw(Vector3 anchor, int slot) =>
            anchor + new Vector3(1.2f - 0.75f * (slot / 3), 0.5f, 0.85f * (slot % 3 - 1));

        /// <summary>Between CONV-01 and the robots, the first slot at the far end of the track.</summary>
        public static Vector3 Assembly(Vector3 anchor, int slot) =>
            anchor + new Vector3(2.9f - 0.48f * slot, FloorSpace.WorkHeight, 0);

        /// <summary>On the chute in front of a CNC, the first slot next to the belt.</summary>
        public static Vector3 CncOut(Vector3 anchor, int slot) =>
            anchor + new Vector3(0, FloorSpace.WorkHeight, -3.15f + 0.6f * slot);

        /// <summary>On the tray where the robot puts its parts.</summary>
        public static Vector3 RobotOut(Vector3 anchor) => anchor + RobotMotion.PlacePoint;
    }
}
