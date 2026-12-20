# 0002: New Unity project in `unity-client/`, Editor 6000.7.1f1

**Status:** accepted, 2026-12-20

**Context.** The folder already held `Virtual_factory/`, a Unity project with the sample assets of the "Get Started" template (254 MB). The spec asks for `unity-client/` and allows Unity 6.3 LTS or 6.7 LTS. Only 6000.7.1f1 is installed.

**Decision.** Milestone 4 creates a clean project in `unity-client/` with Editor 6000.7.1f1. The template is left untouched and is ignored by Git, as are the local tool settings `.claude/` and `.mcp.json`.

**Consequences.** The repository stays small. The owner can delete `Virtual_factory/` at any time.
