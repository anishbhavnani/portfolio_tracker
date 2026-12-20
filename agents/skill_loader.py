"""Load agent skills from agents/skills/<name>/SKILL.md and plan execution waves from their dependencies.

Agents in the same wave have no dependency on each other and run in parallel; each wave waits for the previous one.
"""
from dataclasses import dataclass, field
from pathlib import Path

SKILLS_DIR = Path(__file__).resolve().parent / "skills"
KINDS = ("sub-agent", "parent")


@dataclass(frozen=True)
class Skill:
    name: str
    kind: str
    title: str
    description: str
    goal: str
    backstory: str
    expected_output: str
    instructions: str
    depends_on: tuple = field(default_factory=tuple)
    inputs: tuple = field(default_factory=tuple)


def _parse_value(v: str):
    v = v.strip()
    if v.startswith("[") and v.endswith("]"):
        return tuple(x.strip().strip("'\"") for x in v[1:-1].split(",") if x.strip())
    return v.strip("'\"")


def parse_skill_md(text: str) -> tuple:
    """Returns (frontmatter dict, body). Frontmatter supports `key: value` and `key: [a, b]` on single lines."""
    lines = text.lstrip("\ufeff").splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("SKILL.md must start with a '---' frontmatter block")
    meta = {}
    for i, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            return meta, "\n".join(lines[i + 1:]).strip()
        if line.strip() and not line.lstrip().startswith("#"):
            key, sep, val = line.partition(":")
            if not sep:
                raise ValueError(f"Bad frontmatter line: {line!r}")
            meta[key.strip()] = _parse_value(val)
    raise ValueError("SKILL.md frontmatter is not closed with '---'")


def load_skills(skills_dir: Path = SKILLS_DIR) -> dict:
    """{name: Skill} for every <dir>/SKILL.md, validated (names, kinds, dependencies, exactly one parent)."""
    from services.orchestrator import CONTEXT_KEYS
    skills = {}
    for path in sorted(Path(skills_dir).glob("*/SKILL.md")):
        meta, body = parse_skill_md(path.read_text(encoding="utf-8"))
        name = meta.get("name", "")
        if name != path.parent.name:
            raise ValueError(f"{path}: name '{name}' must match its folder '{path.parent.name}'")
        missing = [k for k in ("kind", "title", "description", "goal", "backstory", "expected_output") if not meta.get(k)]
        if missing:
            raise ValueError(f"{path}: missing frontmatter {missing}")
        if meta["kind"] not in KINDS:
            raise ValueError(f"{path}: kind must be one of {KINDS}")
        deps, inputs = meta.get("depends_on", ()), meta.get("inputs", ())
        if isinstance(deps, str) or isinstance(inputs, str):
            raise ValueError(f"{path}: depends_on and inputs must be [lists]")
        unknown_inputs = set(inputs) - set(CONTEXT_KEYS)
        if unknown_inputs:
            raise ValueError(f"{path}: unknown inputs {sorted(unknown_inputs)}; valid: {CONTEXT_KEYS}")
        skills[name] = Skill(name=name, kind=meta["kind"], title=meta["title"], description=meta["description"],
                             goal=meta["goal"], backstory=meta["backstory"], expected_output=meta["expected_output"],
                             instructions=body, depends_on=tuple(deps), inputs=tuple(inputs))
    parents = [s for s in skills.values() if s.kind == "parent"]
    if len(parents) != 1:
        raise ValueError(f"Exactly one skill must have kind: parent (found {len(parents)})")
    for s in skills.values():
        bad = [d for d in s.depends_on if d not in skills or skills[d].kind == "parent"]
        if bad:
            raise ValueError(f"{s.name}: depends_on {bad} are not sub-agent skills")
    plan_waves(skills)  # raises on cycles
    return skills


def plan_waves(skills: dict) -> list:
    """Topologically group SUB-AGENTS into waves: [[independent...], [depends on wave 1...], ...].
    The parent is not included; it always runs last, after every sub-agent."""
    pending = {n: set(s.depends_on) for n, s in skills.items() if s.kind == "sub-agent"}
    done, waves = set(), []
    while pending:
        ready = sorted(n for n, deps in pending.items() if deps <= done)
        if not ready:
            raise ValueError(f"Dependency cycle among agents: {sorted(pending)}")
        waves.append(ready)
        done.update(ready)
        for n in ready:
            del pending[n]
    return waves


def parent_skill(skills: dict) -> Skill:
    return next(s for s in skills.values() if s.kind == "parent")
