# Agent skills

Each folder holds one agent's `SKILL.md`. The parent agent (`agents/parent_agent.py`) loads these files at runtime. They decide:

| Frontmatter | Meaning |
|---|---|
| `name` | Report key. Must match the folder name and a function in `agents/deterministic.py` (the no-LLM version). |
| `kind` | `sub-agent`, or `parent` (exactly one: it consolidates all sub-agents and decides BUY / SELL / SHORT / HOLD). |
| `title` | Agent role shown to the LLM and in the UI. |
| `depends_on` | Agents whose reports this one needs. Agents with no unmet dependency run **in parallel**; dependent ones wait. The parent implicitly depends on every sub-agent. |
| `inputs` | Which slices of the collected data the agent receives (keys of `services/orchestrator.CONTEXT_KEYS`). |
| `goal`, `backstory`, `expected_output` | CrewAI agent/task fields. `{symbol}` is filled in. |

The markdown body holds the agent's instructions (its method). It is sent to the LLM as the task description.

To add an agent, create `agents/skills/<name>/SKILL.md` and a `<name>(bundle, dep_reports)` function in `agents/deterministic.py`. Then add it to the parent's `depends_on`.
