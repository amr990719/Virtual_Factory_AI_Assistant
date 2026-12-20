using System.IO;
using UnityEditor;
using UnityEngine;
using UnityEngine.Rendering;

namespace Factory.Editor
{
    /// <summary>The generated materials. Existing ones are updated, so references to them stay.</summary>
    sealed class Palette
    {
        const string Folder = "Assets/Factory/Content/Materials/";

        public readonly Material Ground = Lit("Ground", 0x3b4046, 0.15f);
        public readonly Material Area = Lit("Area", 0x4d545c, 0.2f);
        public readonly Material Marking = Lit("Marking", 0xd9b23a, 0.2f);
        public readonly Material Housing = Lit("Housing", 0xcfd5db, 0.45f, emissive: true);
        public readonly Material Dark = Lit("Dark", 0x2a3038, 0.4f);
        public readonly Material Blue = Lit("Blue", 0x235a8c, 0.45f);
        public readonly Material Metal = Lit("Metal", 0x9aa3ac, 0.6f, 0.7f);
        public readonly Material Bright = Lit("Bright metal", 0xdfe5ea, 0.75f, 0.8f);
        public readonly Material RawSteel = Lit("Raw steel", 0x8a6a55, 0.2f, 0.3f);
        public readonly Material Cover = Lit("Cover", 0x2f9e62, 0.5f);
        public readonly Material Robot = Lit("Robot", 0xe8791e, 0.5f);
        public readonly Material Wood = Lit("Wood", 0xa98455, 0.1f);
        public readonly Material Carton = Lit("Carton", 0xc39a66, 0.1f);
        public readonly Material Skin = Lit("Skin", 0xc98f68, 0.2f);
        public readonly Material Trousers = Lit("Trousers", 0x2b3a52, 0.1f);
        public readonly Material Vest = Lit("Vest", 0xffffff, 0.2f);
        public readonly Material Helmet = Lit("Helmet", 0xf2f2f2, 0.6f);
        public readonly Material Wall = Lit("Wall", 0x727c87, 0.15f);
        public readonly Material Lamp = Lit("Lamp", 0xffffff, 0.6f, emissive: true);
        public readonly Material Coolant = Lit("Coolant", 0x8fd8ff, 0.9f, glow: 0x3a8fc0);
        public readonly Material Progress = Lit("Progress", 0x2fc4ff, 0.3f, glow: 0x1c8ec0);
        public readonly Material Selection = Lit("Selection", 0x4fd0ff, 0.3f, glow: 0x4fd0ff);
        public readonly Material Glass = Transparent("Glass", new Color(0.65f, 0.82f, 0.92f, 0.22f));
        public readonly Material Belt;

        public Palette()
        {
            Belt = Lit("Belt", 0xffffff, 0.15f);
            Belt.SetTexture("_BaseMap", BeltTexture());
        }

        static Material Lit(string name, int rgb, float smoothness, float metallic = 0,
            bool emissive = false, int? glow = null)
        {
            var path = $"{Folder}{name}.mat";
            var material = AssetDatabase.LoadAssetAtPath<Material>(path);
            if (material == null)
            {
                material = new Material(Shader.Find("Universal Render Pipeline/Lit"));
                AssetDatabase.CreateAsset(material, path);
            }
            material.SetColor("_BaseColor", Hex(rgb));
            material.SetFloat("_Smoothness", smoothness);
            material.SetFloat("_Metallic", metallic);
            if (emissive || glow != null)
            {
                // The views set the colour of emissive parts, which needs the shader variant. URP
                // checks materials by itself and switches it off again without this flag, or if the
                // colour is black.
                material.EnableKeyword("_EMISSION");
                material.globalIlluminationFlags = MaterialGlobalIlluminationFlags.RealtimeDirectEmission;
                material.SetColor("_EmissionColor", Hex(glow ?? 0x020202));
            }
            EditorUtility.SetDirty(material);
            return material;
        }

        static Material Transparent(string name, Color colour)
        {
            var material = Lit(name, 0xffffff, 0.9f);
            material.SetColor("_BaseColor", colour);
            material.SetFloat("_Surface", 1);
            material.SetFloat("_Blend", 0);
            material.SetFloat("_ZWrite", 0);
            material.SetFloat("_SrcBlend", (float)BlendMode.SrcAlpha);
            material.SetFloat("_DstBlend", (float)BlendMode.OneMinusSrcAlpha);
            material.SetFloat("_SrcBlendAlpha", (float)BlendMode.One);
            material.SetFloat("_DstBlendAlpha", (float)BlendMode.OneMinusSrcAlpha);
            material.SetOverrideTag("RenderType", "Transparent");
            material.EnableKeyword("_SURFACE_TYPE_TRANSPARENT");
            material.renderQueue = (int)RenderQueue.Transparent;
            return material;
        }

        static Color Hex(int rgb) => new Color32(
            (byte)(rgb >> 16), (byte)(rgb >> 8 & 255), (byte)(rgb & 255), 255);

        /// <summary>Half a metre of belt with one light stripe, so that its motion can be seen.</summary>
        static Texture2D BeltTexture()
        {
            const string path = Folder + "Belt.png";
            const int width = 64;
            const int height = 32;
            var picture = new Texture2D(width, height, TextureFormat.RGB24, false);
            for (var x = 0; x < width; x++)
                for (var y = 0; y < height; y++)
                {
                    var chevron = Mathf.Abs(y - height / 2 + 0.5f);
                    var along = Mathf.Repeat(x + chevron, width);
                    picture.SetPixel(x, y, along < 7 ? Hex(0x7d868f) : Hex(0x23272c));
                }
            File.WriteAllBytes(path, picture.EncodeToPNG());
            Object.DestroyImmediate(picture);
            AssetDatabase.ImportAsset(path);
            var importer = (TextureImporter)AssetImporter.GetAtPath(path);
            if (importer.wrapMode != TextureWrapMode.Repeat)
            {
                importer.wrapMode = TextureWrapMode.Repeat;
                importer.textureCompression = TextureImporterCompression.Uncompressed;
                importer.SaveAndReimport();
            }
            return AssetDatabase.LoadAssetAtPath<Texture2D>(path);
        }
    }
}
