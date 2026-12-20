---
name: add-agent
description: Add a new specialist sub-agent to this project's multi-agent stock analysis (skill file, rule-based fallback, wiring into the parent, tests). Use when the user wants a new analyst agent, e.g. sentiment, macro, options or ESG.
argument-hint: <agent_name> [what it should analyse]
disable-model-invocation: true
---

# Add a sub-agent to the multi-agent system

Request: `$ARGUMENTS`. Read `agents/skills/README.md` and one existing skill (e.g. `agents/skills/risk/SKILL.md`) first.

## 1. Decide the design (ask if unclear)
- **name**: snake_case. It is the folder name and the report key.
- **inputs**: which data slices it needs. They must come from `services/orchestrator.CONTEXT_KEYS`. If it needs data that isn't collected yet, add the fetch to `collect_data`, add a key to `llm_context` and `CONTEXT_KEYS`, and keep the slices compact.
- **depends_on**: only the agents whose *reports* it truly needs. Fewer dependencies means more parallelism. Never depend on the parent, and avoid cycles.

## 2. Create `agents/skills/<name>/SKILL.md`
Frontmatter: `name`, `kind: sub-agent`, `title`, `description`, `depends_on: [...]`, `inputs: [...]`, `goal` (may use `{symbol}`), `backstory`, `expected_output`. All on single lines: the parser is not full YAML.
Body: a numbered method using only the provided DATA, ending with exactly one line:
`VERDICT: <Label> (<name>): <one-sentence reason>`.

## 3. Add the rule-based analyst
In `agents/deterministic.py`, add `def <name>(bundle, dep_reports) -> str` that produces the same sections from `bundle` and ends with the same `VERDICT:` line format. Register it in `ANALYSTS`. Keep it pure: no DB or network calls (it runs in a worker thread).

## 4. Wire it in
- Add `<name>` to `depends_on` in `agents/skills/portfolio_strategy/SKILL.md`, and mention its vote in the parent's method if relevant.
- If the risk agent should consider it, add it to risk's `depends_on`. Note that this moves risk to a later wave.
- Optionally add an icon in `app.AGENT_ICONS`.

## 5. Verify
- `python -c "from agents.skill_loader import load_skills, plan_waves; print(plan_waves(load_skills()))"`, then confirm the waves are what you intended.
- Update `tests/test_smoke.py`: the `AGENTS` set, the expected waves in `test_skills_load_and_plan_waves`, and the dependency expectations in `test_llm_agents_run_in_parallel_and_get_dependencies`.
- `python -m pytest tests -q`. All tests must pass.
- Update the agent table in `README.md` and the "Current plan" line in `CLAUDE.md`.
