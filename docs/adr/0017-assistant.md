# 0017: The assistant plans, the server answers

**Status:** accepted, 2026-12-20

**Context.** The assistant must answer questions about the factory from stored evidence, work without any model, and never control the factory or write data. A model can be wrong, slow, unavailable or talked into things.

**Decision.**

- **The model only plans.** It returns a small JSON plan: an intent from a fixed list, asset IDs, a reference ("the selected one", "the previous one"), a time window, or a generated query. The server checks the plan and carries it out with its own parameterised queries, then writes the answer from the rows. A model's words never reach the user as facts.
- **The model never sees stored data.** Its input is the question, the selected asset, and the session's earlier questions with their intents and the assets that the user named or selected. Which machine an answer turned out to be about stays on the server. Stored strings, such as an event summary that says "stop CNC-01", can't instruct it. They are shown as data.
- **A guard runs first**, in both modes: commands, writes, code, instructions to the assistant and questions about secrets are refused before planning. It looks at requests, not at questions about past commands. It is a courtesy more than a barrier: the assistant has no tool that could act on such a request anyway.
- **Demo mode is a deterministic router** over the same tools, so the factory and its evaluation run without a key. In LLM mode it is the fallback when the model fails or its plan is refused, and the answer says which one planned.
- **A field that the plan's kind doesn't use is dropped**, not refused: a query in a template plan, an intent in an unsupported or generated plan. A real model (Qwen3 32B) filled them in nearly every plan, and neither is ever used: a template runs the server's own queries. Refusing them made LLM mode answer nothing itself. Everything else in a plan is still checked strictly. *Added 2026-12-22.*
- **For generated queries, the model also gets the factory's fixed values**: area names, failure modes, component types, sensor kinds, engineers and their skills, and the values of statuses, severities and actions. They come from the configuration and the code, not from a run, so this isn't stored data: no event, alert or reading reaches the model. Without them it guessed spellings, such as `'cooling failure'` for `COOLING_FAILURE`, and the query found nothing. Engineer names are personal names of fictional staff; a real deployment would have to decide whether its staff list may go to the model provider. Without generated queries none of this is sent. *Added 2026-12-22.*
- **A generated or unsupported plan's assets and reference are dropped** as well: only a template reads them. A query names its own assets, and the conversation remembers those the question named. *Added 2026-12-22.*
- **No agent framework.** One plan, one round of tools, one answer. A loop where the model calls tools and reads results would show it stored data and make answers harder to check. The control flow fits in `assistant.py`.
- **Bounded context.** A session keeps its last 6 questions for 30 minutes, at most 500 sessions. Answers aren't kept.
- **Explanations come from recorded rule evaluations** and the graph's causal chain, not from the simulator. Scenario-scheduled faults are never revealed: only an injected fault that an operator command recorded is mentioned, as simulator-only.
- **One rate limit for everyone**, in both modes, because each question costs database reads.

**Consequences.** Questions outside the nine intents need generated queries, so demo mode answers fewer questions. The router matches words: on the first try it understood 14 of 40 supported questions that somebody else had worded, and mostly called the others unsupported. It knows many more phrasings now, but free wording is what LLM mode is for. Answers are terse and regular rather than conversational. The evaluation can score plans and answers exactly.
