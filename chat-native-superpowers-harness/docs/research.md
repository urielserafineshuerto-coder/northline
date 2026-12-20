# Research notes

These sources informed the harness boundaries and workflow. They are context, not evidence that this project has benchmarked coding-agent performance.

- **SWE-agent — “Agent-Computer Interfaces Enable Automated Software Engineering” (2024):** emphasizes the design of interfaces for repository navigation, editing, and test execution. Here, those actions stay with the active chat's workspace tools, with small helpers for inventory and reporting only. https://arxiv.org/abs/2405.15793
- **OpenHands — “An Open Platform for AI Software Developers as Generalist Agents” (2024):** describes modular agent/runtime design and highlights execution isolation as a platform concern. This harness borrows the separation of responsibilities but deliberately adds no agents, containers, or runtime. https://arxiv.org/abs/2407.16741
- **SWE-Bench+ — “Enhanced Coding Benchmark for LLMs” (2024):** discussion of solution leakage and weak-test risks supports careful test claims and explicit self-review labeling; passing tests alone do not establish correctness. https://arxiv.org/abs/2410.06992
- **SWE-bench Goes Live! (2025):** motivates caution about task freshness and repository diversity when making general coding claims. This harness makes no benchmark or performance claims. https://arxiv.org/abs/2505.23419

## Implications

1. Keep the chat's repository-facing interface explicit and task-bounded.
2. Separate skill discovery and record formatting from reasoning and code execution; the helpers do not invoke models, execute skills, or make network calls.
3. Preserve actual check outcomes and limitations rather than claiming tests prove correctness.
4. State that this is a single-chat self-review workflow, does not resume after session end, and provides no OS/container isolation.
