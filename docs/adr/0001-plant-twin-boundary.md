# 0001: Shared equations, separate parameters

**Status:** accepted, 2026-12-20

**Context.** The twin must run the same thermal equation as the plant, but it must not import the plant or see latent values.

**Decision.** Pure equations, configuration, commands and observations live in `factory.domain`, which both sides may import. State lives only in `factory.plant` or `factory.twin`. The plant calls the equations with latent parameters, and the twin with nominal ones.

Four `import-linter` contracts enforce the direction of imports. Tests check that no frame names a latent value or an uninspected fault, and that two runs that differ only in a hidden cooling fault produce identical frames, apart from the readings, until the inspection finding.

Two observable values need care:

- **Inspection end time.** It depends on the hidden fault, so `phase_ends_at` is empty during an inspection.
- **Drive power tags.** `power_w` of robots and conveyors is exactly 400 V times the true current, without noise. The twin must base its current checks on the motor-current sensor, not on this tag, or a sensor dropout would have no effect on it.

**Consequences.** The twin's model has the same structure as the plant, so residuals come only from parameter changes, noise and bias. That is more favourable than a real factory, and the README says so.
