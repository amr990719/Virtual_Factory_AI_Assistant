# 0015: The scene is generated, and the floor is built from the backend's layout

**Status:** accepted, 2026-12-20

**Context.** The positions of machines, belts, queues and service points are in `backend/config/`. A copy in a Unity scene would drift away from it. Scene files written by hand are fragile.

**Decision.**

- The scene contains only the camera, the light, the ground, the interface and empty managers. At run time, `FactoryFloor` builds the machines from `/api/layout` with prefabs, and builds them again if the configuration version changes.
- The editor script `ContentBuilder` (menu **Factory > Rebuild the content**) makes the materials, meshes, prefabs and the scene from code, through the Editor's own API. The results are committed.
- All models are built from simple shapes. No asset, texture or model is downloaded.
- A part on the floor exists only while its `part_id` is in the shown steps. `PartBoard` reuses the objects.

**Consequences.** To change a prefab, change `PrefabWorkshop.cs` and rebuild. Changes made by hand in the Editor are lost at the next rebuild. The scene looks empty in the Editor until it runs with a backend.
