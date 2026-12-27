# 0024: The prompt, the model and the graph stay as they are

**Status:** accepted, 2026-12-24. Extends [0018](0018-generated-cypher.md), [0022](0022-facts-in-the-cypher-prompt.md) and [0023](0023-manager-and-specialists.md)

**Context.** The owner asked for the accuracy of Cypher-only mode to approach 100 % on unseen questions. Five agents looked for the causes of wrong answers, built four new versions and measured them against the unchanged system. The questions were new, the keys came from PostgreSQL, the rules were written down before each run, and the answers were graded without knowing the version.

**Decision.** Nothing in `ai/` or `graph/` changes, because no version was measurably better.

- **Another output format** (each asked fact with its source, whether the user wants a change, and what isn't stored): 140 of 188 right, against 145. The same format with a rewritten, shorter prompt: 146. Both recognise hidden requests to change something better, and both lose about as much on history and on questions with several facts.
- **The old plan field with only the request detection and four more rules:** 70 and 75 of 94, against about 72. The limit fixed beforehand was 77.
- **Another model:** GLM-5 answers 104 of 120 sealed questions, exactly like Qwen3 235B, for about four times the price. On questions that Qwen had failed, it had looked much better (16 of 35 right). Such a selection flatters every second try.
- **Another shape of the graph** (periods of a state as nodes): dropped. Every fact that was missed can be read from today's graph.
- **Checks that refuse a query whatever the question:** none of seven caught enough wrong queries without also stopping right ones, or it rested on a single question.
- **Voting over three tries:** estimated at +0.4 points for three times the requests. Not built.

**Alternatives that need the owner.** The model could be told that its query found nothing. The rule against that ([0017](0017-assistant.md)) costs at most about 7 of 142 answers here. It stays.

**Consequences.** The next change needs a bigger lever than wording, or many more questions: with 120 questions, only a difference of about 5 to 9 points can be seen. One run of the unchanged system had 98 right and the next one 104, although nothing had changed. So a gain of a few questions in a single run means nothing. The measurements are in [test-results.md](../test-results.md).
