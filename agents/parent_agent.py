"""Parent agent: hands each sub-agent its slice of the collected data, runs the sub-agents in dependency waves
(parallel within a wave), then consolidates every report into one final decision: BUY / SELL / SHORT / HOLD.

The data itself is collected once beforehand by services/orchestrator.collect_data (the "bundle").
Each agent runs as an LLM agent when one is available; otherwise, or if its LLM call fails or times out, the
matching rule-based analyst in agents/deterministic.py runs instead. One agent failing never fails the analysis.
"""
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout, wait

from config import AGENT_TIMEOUT_SECONDS
from agents import deterministic
from agents.crew_agents import llm_available, run_llm_agent
from agents.skill_loader import load_skills, plan_waves, parent_skill
from services.analysis_engine import ACTIONS
from services.orchestrator import context_dict_for, context_for
from services.price_plan import plan_for, price_levels

DECISION_RE = re.compile(r"^\s*`?DECISION:\s*(\{.*\})`?\s*$", re.MULTILINE)


def parse_decision(text):
    """Split the parent's LLM output into (report_without_decision_line, decision dict or None)."""
    matches = list(DECISION_RE.finditer(text or ""))
    if not matches:
        return text, None
    m = matches[-1]
    try:
        d = json.loads(m.group(1))
        action = str(d.get("action", "")).upper().strip()
        conf = float(d.get("confidence"))
    except Exception:
        return text, None
    if action not in ACTIONS or not 0 <= conf <= 1:
        return text, None
    clean = (text[:m.start()] + text[m.end():]).strip()
    out = {"action": action, "confidence": round(conf, 3), "rationale": str(d.get("rationale", "")).strip()}
    llm_plan = {k: d.get(k) for k in ("entry", "target", "stop_loss", "hold_until") if d.get(k) not in (None, "")}
    if llm_plan:
        out["llm_plan"] = llm_plan
    return clean, out


def attach_plan(bundle, decision):
    """Add price levels for every action and the plan for the decided one. Sane LLM-proposed prices override the rules."""
    p = bundle["prediction"]
    levels = bundle.get("price_levels") or price_levels(p, bundle.get("broker"))
    plan = plan_for(decision["action"], levels)
    llm, price = decision.pop("llm_plan", None) or {}, levels["price"] or 0

    def sane(v):
        try:
            v = float(v)
        except (TypeError, ValueError):
            return None
        return round(v, 2) if price and 0.4 * price <= v <= 2.5 * price else None

    used = {}
    for key, field in (("entry", "entry_high"), ("target", "target"), ("stop_loss", "stop_loss")):
        v = sane(llm.get(key))
        if v is not None:
            plan[field] = used[key] = v
    if isinstance(llm.get("hold_until"), str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", llm["hold_until"]):
        plan["hold_until"] = used["hold_until"] = llm["hold_until"]
    if used:
        plan["source"] = "llm-parent (" + ", ".join(used) + ") + rules"
        plan["summary"] = (f"Parent agent: {decision['action']} with entry {plan.get('entry_high')}, target {plan.get('target')}, "
                           f"stop {plan.get('stop_loss')}, hold until {plan.get('hold_until')}.")
        if plan.get("target") and plan.get("stop_loss") and price:
            risk = abs(price - plan["stop_loss"])
            plan["risk_reward"] = round(abs(plan["target"] - price) / risk, 2) if risk else None
    decision["plan"], decision["levels"] = plan, levels
    return decision


def _run_one(skill, bundle, dep_reports, use_llm):
    """Returns (report, mode, seconds). Tries the LLM, falls back to the rule-based analyst."""
    t0 = time.monotonic()
    report, mode = _attempt(skill, bundle, dep_reports, use_llm)
    return report, mode, round(time.monotonic() - t0, 2)


def _attempt(skill, bundle, dep_reports, use_llm):
    error = ""
    if use_llm:
        try:
            return run_llm_agent(skill, bundle["symbol"], context_for(bundle, skill.inputs), dep_reports), "llm"
        except Exception as e:
            error = f"{type(e).__name__}: {e}"[:200]
    fn = deterministic.ANALYSTS.get(skill.name)
    if fn is None:
        return f"_No rule-based analyst for skill '{skill.name}'; it needs an LLM._ {error}".strip(), "skipped"
    return fn(bundle, dep_reports), ("rules" if not error else f"rules (LLM failed: {error})")


def run_analysis(bundle, use_llm=True, skills=None, timeout=None):
    """Returns {"reports": {agent: markdown}, "decision": {action, confidence, rationale, decided_by},
    "trace": {...execution plan and per-agent mode/timing...}, "generated_by": str}."""
    skills = skills or load_skills()
    timeout = AGENT_TIMEOUT_SECONDS if timeout is None else timeout
    use_llm = bool(use_llm) and llm_available()
    waves = plan_waves(skills)
    reports, agents_trace = {}, {}

    for i, wave in enumerate(waves, start=1):
        pool = ThreadPoolExecutor(max_workers=len(wave), thread_name_prefix=f"wave{i}")
        futures = {}
        for name in wave:
            deps = {d: reports[d] for d in skills[name].depends_on}
            futures[pool.submit(_run_one, skills[name], bundle, deps, use_llm)] = name
        wait(futures, timeout=timeout)
        pool.shutdown(wait=False, cancel_futures=True)  # don't block on a hung LLM call
        for fut, name in futures.items():
            if fut.done() and not fut.exception():
                reports[name], mode, secs = fut.result()
            else:
                why = f"LLM timed out after {timeout}s" if not fut.done() else f"error: {fut.exception()}"
                deps = {d: reports[d] for d in skills[name].depends_on}
                reports[name], mode, secs = _run_one(skills[name], bundle, deps, use_llm=False)
                mode = f"{mode} ({why})"[:200]
            agents_trace[name] = {"wave": i, "mode": mode, "depends_on": list(skills[name].depends_on), "seconds": secs,
                                  "data": context_dict_for(bundle, skills[name].inputs)}  # what it analysed (for the UI)

    parent = parent_skill(skills)
    sub_reports = {n: reports[n] for n in reports}  # the parent sees every sub-agent
    started = time.monotonic()
    decision, mode = None, "rules"
    if use_llm:
        try:
            pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="parent")
            fut = pool.submit(run_llm_agent, parent, bundle["symbol"], context_for(bundle, parent.inputs), sub_reports)
            pool.shutdown(wait=False)
            text, decision = parse_decision(fut.result(timeout=timeout))
            if decision:
                decision["decided_by"], mode = "llm-parent", "llm"
                reports[parent.name] = text
            else:
                mode = "rules (LLM gave no valid DECISION line)"
        except FuturesTimeout:
            mode = f"rules (LLM timed out after {timeout}s)"
        except Exception as e:
            mode = f"rules (LLM failed: {type(e).__name__}: {e})"[:200]
    if decision is None:
        decision = attach_plan(bundle, deterministic.decide(bundle, sub_reports))
        decision["decided_by"] = "rules"
        reports[parent.name] = deterministic.portfolio_strategy(bundle, sub_reports, decision)
    else:
        attach_plan(bundle, decision)
    agents_trace[parent.name] = {"wave": len(waves) + 1, "mode": mode, "depends_on": list(sub_reports),
                                 "seconds": round(time.monotonic() - started, 2),
                                 "data": context_dict_for(bundle, parent.inputs)}

    modes = {t["mode"] for t in agents_trace.values()}
    generated_by = ("multi-agent-llm" if modes == {"llm"} else
                    "multi-agent-rules" if "llm" not in modes else "multi-agent-mixed")
    trace = {"waves": waves + [[parent.name]], "agents": agents_trace, "llm_enabled": use_llm}
    return {"reports": reports, "decision": decision, "trace": trace, "generated_by": generated_by}
