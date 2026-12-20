# 0008: A lost signal means caution, not a trip

**Status:** accepted, 2026-12-20

**Context.** Without a temperature reading the twin can't tell whether a CNC is safe. Stopping at once would cost production for a loose cable. Doing nothing could hide an overheating machine.

**Decision.** Health becomes `UNKNOWN` at once. After 5 s the twin derates the machine and sends an electrician with a `HIGH` order. After 120 s without the reading it stops the machine. A repair needs the machine stopped, so in `sensor_dropout` the planned stop for the repair comes first, at 87 s.

The expected-behaviour model keeps running meanwhile, but it doesn't replace the reading: it describes a healthy machine, which is the very thing in doubt.

**Consequences.** A machine can overheat unnoticed for up to 120 s, at 70 % speed and with extra cooling. A lost vibration or current signal is treated in the same way.
