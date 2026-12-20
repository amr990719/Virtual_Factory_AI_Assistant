using System.IO;
using Factory.App;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.Rendering;
using UnityEngine.Rendering.Universal;
using UnityEngine.UIElements;

namespace Factory.Editor
{
    /// <summary>
    /// Makes the materials, meshes, prefabs and the scene. Run it again after changing the code that
    /// describes them. Paths stay, so references from elsewhere keep working.
    /// </summary>
    public static class ContentBuilder
    {
        public const string ScenePath = "Assets/Factory/Scenes/Factory.unity";
        const string Content = "Assets/Factory/Content";

        [MenuItem("Factory/Rebuild the content")]
        public static void Rebuild()
        {
            foreach (var folder in new[]
                     {
                         Content + "/Materials", Content + "/Meshes", Content + "/Prefabs",
                         "Assets/Factory/Scenes",
                     })
                Directory.CreateDirectory(folder);
            AssetDatabase.Refresh();
            var look = new Palette();
            BuildScene(look, new PrefabWorkshop(look));
            AssetDatabase.SaveAssets();
            Debug.Log("The factory's content is rebuilt");
        }

        static void BuildScene(Palette look, PrefabWorkshop workshop)
        {
            var scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);

            var floor = new GameObject("Factory floor").AddComponent<FactoryFloor>();
            floor.Wire(workshop.Cnc(), workshop.Robot(), workshop.Conveyor(), workshop.Engineer(),
                workshop.Workpiece(), workshop.Area(), workshop.FinishedGoods(), workshop.RawRack(),
                workshop.MaintenanceRoom(), workshop.Track());
            Shapes.Box("Ground", null, new Vector3(16, -0.05f, 5), new Vector3(240, 0.1f, 200),
                look.Ground);

            var rig = MakeCamera();
            MakeLight();

            var document = new GameObject("Interface").AddComponent<UIDocument>();
            document.panelSettings = Panel();
            document.visualTreeAsset =
                AssetDatabase.LoadAssetAtPath<VisualTreeAsset>("Assets/Factory/UI/Dashboard.uxml");

            var app = new GameObject("Application");
            var selection = app.AddComponent<SelectionController>();
            app.AddComponent<FactoryBootstrap>().Wire(floor, rig, selection, document);

            EditorSceneManager.SaveScene(scene, ScenePath);
            EditorBuildSettings.scenes = new[] { new EditorBuildSettingsScene(ScenePath, true) };
        }

        static CameraRig MakeCamera()
        {
            var holder = new GameObject("Main Camera") { tag = "MainCamera" };
            var camera = holder.AddComponent<Camera>();
            camera.clearFlags = CameraClearFlags.SolidColor;
            camera.backgroundColor = new Color32(0x1d, 0x22, 0x29, 255);
            camera.fieldOfView = 38;
            camera.nearClipPlane = 0.2f;
            camera.farClipPlane = 180;
            holder.AddComponent<UniversalAdditionalCameraData>().antialiasing =
                AntialiasingMode.SubpixelMorphologicalAntiAliasing;
            return holder.AddComponent<CameraRig>();
        }

        static void MakeLight()
        {
            var sun = new GameObject("Light").AddComponent<Light>();
            sun.type = LightType.Directional;
            sun.transform.rotation = Quaternion.Euler(52, -28, 0);
            sun.intensity = 1.5f;
            sun.color = new Color(1, 0.97f, 0.92f);
            sun.shadows = LightShadows.Soft;
            sun.shadowStrength = 0.75f;
            RenderSettings.ambientMode = AmbientMode.Trilight;
            RenderSettings.ambientSkyColor = new Color(0.52f, 0.57f, 0.64f);
            RenderSettings.ambientEquatorColor = new Color(0.40f, 0.43f, 0.47f);
            RenderSettings.ambientGroundColor = new Color(0.22f, 0.23f, 0.25f);
            RenderSettings.skybox = null;
        }

        static PanelSettings Panel()
        {
            const string path = "Assets/Factory/UI/PanelSettings.asset";
            var panel = AssetDatabase.LoadAssetAtPath<PanelSettings>(path);
            if (panel == null)
            {
                panel = ScriptableObject.CreateInstance<PanelSettings>();
                AssetDatabase.CreateAsset(panel, path);
            }
            panel.themeStyleSheet =
                AssetDatabase.LoadAssetAtPath<ThemeStyleSheet>("Assets/Factory/UI/Factory.tss");
            panel.scaleMode = PanelScaleMode.ScaleWithScreenSize;
            panel.referenceResolution = new Vector2Int(1920, 1080);
            panel.screenMatchMode = PanelScreenMatchMode.MatchWidthOrHeight;
            panel.match = 0.5f;
            EditorUtility.SetDirty(panel);
            return panel;
        }
    }
}
