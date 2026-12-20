# 0006: One fault episode per asset, one work order per episode

**Status:** accepted, 2026-12-20

**Context.** One fault raises several alerts: an advisory, then a warning, then a trip. Each could trigger its own reaction and its own work order.

**Decision.** The first alert on an asset opens an episode. Later alerts join it, and a worse one raises the priority of the open work order. The episode ends when the asset restarts, when an inspection finds nothing, or when every alert clears by itself. A new alert before that joins the episode, even if its work order has closed.

**Every lasting alert leads to an inspection in the end.** A warning that derating cleared gets a `LOW` order, because the cause is still there. A warning that derating can't clear gets a `NORMAL` order after 300 s, and an advisory that never becomes a warning gets a `LOW` order after 600 s. Random-operation tests showed the need for the last rule: a machine running slowly with failed cooling never reached the warning limit, so nobody was ever sent.

**A visit may come too early.** A sensor can fail after the inspection, while the repair is under way. The order would then close with a fault left, and the machine would never pass its restart checks. So a closed order is reopened while an alert of its episode stays active: one episode, one order, as many visits as needed. The independent review of Milestone 2 found this case.

**Consequences.** Two independent faults on one asset share an episode. The inspection reports both, and the order is queued again until each is repaired. The specification asks for none of these delays. They are settings in `twin.yaml`, or follow from them. A wrong model would cause an inspection every 600 s or so, which is meant to be noticed.
