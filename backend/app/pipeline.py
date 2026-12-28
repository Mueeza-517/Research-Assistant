"""Orchestration: agents ko tarteeb se chalata hai aur human checkpoints par rukta hai."""
import json
import re
import uuid
from pathlib import Path

from . import agents

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
RUNS: dict[str, dict] = {}


def save(run):
    DATA_DIR.mkdir(exist_ok=True)
    (DATA_DIR / f"{run['id']}.json").write_text(json.dumps(run, ensure_ascii=False, indent=1), encoding="utf-8")


def load(run_id: str):
    if run_id in RUNS:
        return RUNS[run_id]
    if not re.fullmatch(r"[0-9a-f]{32}", run_id):
        return None
    path = DATA_DIR / f"{run_id}.json"
    if not path.exists():
        return None
    run = json.loads(path.read_text(encoding="utf-8"))
    if run["status"] == "running":
        run["status"], run["error"] = "error", "Server restart hua tha. Naya run shuru karein."
    if run.get("baseline_status") == "running":
        run["baseline_status"] = None
    RUNS[run_id] = run
    return run


def new_run(params: dict) -> dict:
    run = {
        **params,
        "id": uuid.uuid4().hex,
        "status": "running",
        "stage": "search",
        "error": None,
        "warnings": [],
        "queries": [],
        "papers": [],
        "extractions": [],
        "comparison": None,
        "gaps": [],
        "usage": {"calls": 0, "tokens": 0},
        "baseline": None,
        "baseline_status": None,
    }
    RUNS[run["id"]] = run
    save(run)
    return run


def _stage(run, name):
    run["stage"], run["status"] = name, "running"
    save(run)


def _fail(run, exc):
    run["status"], run["error"] = "error", str(exc) or type(exc).__name__
    save(run)


def included_papers(run):
    return [p for p in run["papers"] if p["decision"] == "include"]


async def start(llm, run):
    try:
        _stage(run, "search")
        run["papers"] = await agents.search_agent(llm, run)
        if not run["papers"]:
            raise RuntimeError("Koi paper nahi mila. " + " ".join(run["warnings"]))
        _stage(run, "screening")
        await agents.screening_agent(llm, run)
        if any(p["decision"] == "uncertain" for p in run["papers"]):
            run["status"] = "awaiting_screening"  # human checkpoint 1
            save(run)
            return
        await analyse(llm, run)
    except Exception as exc:  # background task: error UI tak pohanchana hai
        _fail(run, exc)


async def analyse(llm, run):
    try:
        included = included_papers(run)
        if not included:
            raise RuntimeError("Screening ke baad koi paper include nahi hua. Criteria narm karein.")
        _stage(run, "extraction")
        run["extractions"] = await agents.extraction_agent(llm, run, included)
        _stage(run, "comparison")
        run["comparison"] = await agents.comparison_agent(llm, run, run["extractions"])
        _stage(run, "gaps")
        gaps = await agents.gap_agent(llm, run, included, run["comparison"])
        if run["use_verification"]:
            _stage(run, "verification")
            gaps = await agents.verification_agent(llm, gaps, included, run["usage"])
            flagged = [g for g in gaps if g["status"] == "flagged"]
            if flagged:  # feedback loop: sirf ek dafa
                fixed = await agents.gap_agent(llm, run, included, run["comparison"], rejected=flagged)
                fixed = await agents.verification_agent(llm, fixed, included, run["usage"])
                if fixed:
                    gaps = [g for g in gaps if g["status"] == "supported"] + fixed
        else:
            for gap in gaps:
                gap["status"] = "unverified"
        for i, gap in enumerate(gaps, 1):
            gap["id"] = f"G{i}"
        run["gaps"] = gaps
        run["stage"], run["status"] = "approval", "awaiting_approval"  # human checkpoint 2
        save(run)
    except Exception as exc:
        _fail(run, exc)


async def baseline(llm, run):
    """Single LLM vs multi-agent. Dono ke gaps ko ek hi checker se naapte hain."""
    try:
        included = included_papers(run)
        usage = {"calls": 0, "tokens": 0}
        gaps = await agents.single_llm_baseline(llm, run, included, usage)
        eval_usage = {"calls": 0, "tokens": 0}  # measurement ka kharcha alag
        await agents.verification_agent(llm, gaps, included, eval_usage)
        multi = json.loads(json.dumps(run["gaps"]))
        if not run["use_verification"]:
            await agents.verification_agent(llm, multi, included, eval_usage)
        run["baseline"] = {
            "gaps": gaps,
            "single": {**agents.support_stats(gaps), **usage},
            "multi": {**agents.support_stats(multi), **run["usage"]},
        }
        run["baseline_status"] = "done"
    except Exception as exc:
        run["baseline_status"] = f"error: {exc}"
    save(run)


def to_markdown(run) -> str:
    papers = included_papers(run)
    lines = [f"# Literature Review: {run['question']}", ""]
    lines += ["> AI-generated draft. Claims abstracts se check hue hain, full text se nahi.", ""]
    lines += [f"Screened: {len(run['papers'])} | Included: {len(papers)}", ""]
    by_id = {r["id"]: r for r in run["extractions"]}
    lines += ["## Included studies", ""]
    for p in papers:
        row = by_id.get(p["id"], {})
        lines += [f"### [{p['id']}] {p['title']} ({p['year']})", ""]
        for key in ("objective", "method", "data_or_tools", "findings", "limitations"):
            lines.append(f"- **{key.replace('_', ' ').title()}:** {row.get(key, 'not stated')}")
        lines.append("")
    for key, items in (run["comparison"] or {}).items():
        lines += [f"## {key.title()}", ""] + [f"- {x}" for x in items] + [""]
    lines += ["## Research gaps", ""]
    for gap in run["gaps"]:
        lines += [f"### {gap['title']} ({gap['status']})", "", gap["description"], ""]
        for e in gap["evidence"]:
            mark = "" if e.get("ok", True) else f" (NOT VERIFIED: {e.get('problem')})"
            lines.append(f"- [{e.get('paper_id')}] {e.get('claim')}{mark}")
        lines.append("")
    lines += ["## References", ""]
    lines += [f"- [{p['id']}] {', '.join(p['authors'][:6])} ({p['year']}). {p['title']}. {p['url']}" for p in papers]
    return "\n".join(lines) + "\n"
