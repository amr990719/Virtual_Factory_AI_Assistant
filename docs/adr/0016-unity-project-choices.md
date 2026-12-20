# 0016: Smaller choices in the Unity project

**Status:** accepted, 2026-12-20

- **Packages.** The project keeps only what it uses: URP, Input System, Newtonsoft JSON, the Test Framework, the Visual Studio integration and the Pipeline package. Versions are pinned in `Packages/manifest.json` and `packages-lock.json`.
- **Pipeline package.** `com.unity.pipeline` lets the Unity CLI drive the open Editor. It runs tests, builds and takes screenshots. It isn't part of a release build.
- **Dashboard in UI Toolkit.** Text, charts and the graph are drawn with one system. The charts use `Painter2D`, so no chart package is needed.
- **Vertical sync is on.** Without it, the application would draw as many pictures as the graphics card can, for no benefit.
- **Silenced analyzer rules.** Play Mode starts without reloading the code, as in Unity's template, which is faster. Static state then survives from one Play Mode to the next, and `UAL0010` and `UAL0013` warn about every static field. All of them are constants or a cache of types, except `FactoryBootstrap.Connect`, which only tests replace, and they put it back. So the `csc.rsp` files silence these two rules. **New static state that changes must be reset by hand.** The `csc.rsp` format can't hold this explanation, so it is here.
- **Standalone means Mono.** The installed Editor has no IL2CPP support for Windows. Nothing in the code depends on Mono, but an IL2CPP build is untested.
