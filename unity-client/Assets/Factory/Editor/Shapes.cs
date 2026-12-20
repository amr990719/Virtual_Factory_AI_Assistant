using System.Collections.Generic;
using UnityEngine;

namespace Factory.Editor
{
    /// <summary>Puts simple shapes together. Sizes are metres, and nothing has a collider.</summary>
    static class Shapes
    {
        public static Transform Empty(string name, Transform parent, Vector3 position = default)
        {
            var created = new GameObject(name).transform;
            created.SetParent(parent, false);
            created.localPosition = position;
            return created;
        }

        public static Transform Box(
            string name, Transform parent, Vector3 centre, Vector3 size, Material material) =>
            Primitive(PrimitiveType.Cube, name, parent, centre, size, material);

        public static Transform Ball(
            string name, Transform parent, Vector3 centre, float diameter, Material material) =>
            Primitive(PrimitiveType.Sphere, name, parent, centre, Vector3.one * diameter, material);

        /// <summary>Upright. Its local y axis is the axis of the cylinder.</summary>
        public static Transform Cylinder(string name, Transform parent, Vector3 centre,
            float diameter, float height, Material material) =>
            Primitive(PrimitiveType.Cylinder, name, parent, centre,
                new Vector3(diameter, height / 2, diameter), material);

        /// <summary>Lying along z.</summary>
        public static Transform Roller(string name, Transform parent, Vector3 centre,
            float diameter, float length, Material material)
        {
            var roller = Cylinder(name, parent, centre, diameter, length, material);
            roller.localRotation = Quaternion.Euler(90, 0, 0);
            return roller;
        }

        public static Transform Shape(
            string name, Transform parent, Vector3 position, Mesh mesh, Material material)
        {
            var shape = Empty(name, parent, position);
            shape.gameObject.AddComponent<MeshFilter>().sharedMesh = mesh;
            shape.gameObject.AddComponent<MeshRenderer>().sharedMaterial = material;
            return shape;
        }

        static Transform Primitive(PrimitiveType type, string name, Transform parent, Vector3 centre,
            Vector3 size, Material material)
        {
            var created = GameObject.CreatePrimitive(type);
            Object.DestroyImmediate(created.GetComponent<Collider>());
            created.name = name;
            created.transform.SetParent(parent, false);
            created.transform.localPosition = centre;
            created.transform.localScale = size;
            created.GetComponent<MeshRenderer>().sharedMaterial = material;
            return created.transform;
        }

        /// <summary>
        /// A turned part: a stack of rings, each given by its radius and height, with flat shading.
        /// The bottom is at y = 0.
        /// </summary>
        public static Mesh Turned(string name, int sides, params (float Radius, float Height)[] profile)
        {
            var vertices = new List<Vector3>();
            var triangles = new List<int>();
            Vector3 Point(int side, float radius, float y)
            {
                var angle = 2 * Mathf.PI * side / sides;
                return new Vector3(Mathf.Sin(angle) * radius, y, Mathf.Cos(angle) * radius);
            }
            void Triangle(Vector3 a, Vector3 b, Vector3 c)
            {
                foreach (var corner in new[] { a, b, c })
                {
                    triangles.Add(vertices.Count);
                    vertices.Add(corner);
                }
            }
            void Band((float Radius, float Height) low, (float Radius, float Height) high)
            {
                for (var i = 0; i < sides; i++)
                {
                    var a = Point(i, low.Radius, low.Height);
                    var b = Point(i + 1, low.Radius, low.Height);
                    var c = Point(i, high.Radius, high.Height);
                    var d = Point(i + 1, high.Radius, high.Height);
                    if (low.Radius > 0)
                        Triangle(a, b, c);
                    if (high.Radius > 0)
                        Triangle(b, d, c);
                }
            }
            Band((0, 0), profile[0]);
            for (var i = 1; i < profile.Length; i++)
                Band(profile[i - 1], profile[i]);
            var mesh = new Mesh { name = name };
            mesh.SetVertices(vertices);
            mesh.SetTriangles(triangles, 0);
            mesh.RecalculateNormals();
            mesh.RecalculateBounds();
            return mesh;
        }
    }
}
