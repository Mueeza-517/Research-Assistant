"""Chhe agents. Har agent ek focused prompt hai; verification mein code checks bhi hain."""
import json
import re

from . import sources

GAP_FORMAT = (
    '{"gaps":[{"title":"...","description":"...","evidence":'
    '[{"paper_id":"P1","claim":"what this paper shows","quote":"exact words copied from its abstract"}]}]}'
)


def _batches(items, size):
    for i in range(0, len(items), size):
        yield items[i : i + size]


def _papers_block(papers):
    return json.dumps(
        [{"id": p["id"], "title": p["title"], "abstract": p["abstract"][:2500]} for p in papers],
        ensure_ascii=False,
    )


def _dicts(value):
    """Model ke output se sirf sahi shakal wale items rakho."""
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


# 1. Research Search Agent
async def search_agent(llm, run):
    out = await llm.json(
        "Write 3 short keyword search queries (3-6 words each, English) for academic databases.\n"
        f"Research question: {run['question']}\n"
        'Return {"queries":["..."]}',
        run["usage"],
    )
    queries = [str(q) for q in out.get("queries", [])][:3] or [run["question"]]
    papers, warnings = await sources.search(queries, run["max_papers"])
    run["queries"] = queries
    run["warnings"] += warnings
    return papers


# 2. Screening Agent
async def screening_agent(llm, run):
    for batch in _batches(run["papers"], 10):
        out = await llm.json(
            "Screen each paper by title and abstract. Decision is include, exclude, or uncertain. "
            "Use uncertain whenever the abstract is not enough to decide.\n"
            f"Research question: {run['question']}\n"
            f"Include if: {run['include_criteria'] or 'relevant to the question'}\n"
            f"Exclude if: {run['exclude_criteria'] or 'not relevant'}\n"
            f"Papers: {_papers_block(batch)}\n"
            'Return {"decisions":[{"id":"P1","decision":"include","reason":"..."}]}',
            run["usage"],
        )
        by_id = {str(d.get("id")): d for d in _dicts(out.get("decisions"))}
        for paper in batch:
            d = by_id.get(paper["id"], {})
            decision = d.get("decision")
            # Jawab na mile to insaan decide kare, chup chaap exclude nahi karna
            paper["decision"] = decision if decision in ("include", "exclude") else "uncertain"
            paper["reason"] = str(d.get("reason", "Agent ne decision nahi diya."))


# 3. Information Extraction Agent
async def extraction_agent(llm, run, included):
    rows = []
    for batch in _batches(included, 6):
        out = await llm.json(
            "Extract from each abstract. Write 'not stated' when the abstract does not say it.\n"
            f"Papers: {_papers_block(batch)}\n"
            'Return {"papers":[{"id":"P1","objective":"","method":"","data_or_tools":"",'
            '"findings":"","limitations":""}]}',
            run["usage"],
        )
        ids = {p["id"] for p in batch}
        rows += [r for r in _dicts(out.get("papers")) if r.get("id") in ids]
    return rows


# 4. Comparison Agent
async def comparison_agent(llm, run, extractions):
    out = await llm.json(
        "Compare these studies. Cite paper ids in every item.\n"
        f"Research question: {run['question']}\n"
        f"Extracted data: {json.dumps(extractions, ensure_ascii=False)}\n"
        'Return {"themes":["..."],"differences":["..."],"contradictions":["..."]}',
        run["usage"],
    )
    return {k: [str(x) for x in out.get(k) or []] for k in ("themes", "differences", "contradictions")}


# 5. Research Gap Agent
async def gap_agent(llm, run, included, comparison, rejected=None):
    feedback = ""
    if rejected:
        feedback = (
            "\nThe verifier rejected these gaps. Fix them using only what the abstracts support, "
            f"or drop them: {json.dumps(rejected, ensure_ascii=False)}\n"
            "Return only the corrected gaps."
        )
    out = await llm.json(
        "Propose up to 4 research gaps. Each needs evidence with an exact quote from an abstract. "
        "Do not claim that no research exists anywhere; speak only about these papers.\n"
        f"Research question: {run['question']}\n"
        f"Comparison: {json.dumps(comparison, ensure_ascii=False)}\n"
        f"Papers: {_papers_block(included)}{feedback}\nReturn {GAP_FORMAT}",
        run["usage"],
    )
    return clean_gaps(out)


def clean_gaps(out):
    return [
        {
            "title": str(g.get("title", "")),
            "description": str(g.get("description", "")),
            "evidence": _dicts(g.get("evidence")),
        }
        for g in _dicts(out.get("gaps"))[:4]
        if g.get("title")
    ]


def _norm(text):
    return re.sub(r"[^a-z0-9]+", " ", str(text).lower()).strip()


def check_quote(evidence, papers_by_id):
    """Code se check (LLM nahi): paper asli ho aur quote abstract mein maujood ho."""
    paper = papers_by_id.get(evidence.get("paper_id"))
    if not paper:
        return "paper id does not exist in the included papers"
    quote = _norm(evidence.get("quote", ""))
    if len(quote.split()) < 4:
        return "quote is missing or too short"
    if f" {quote} " not in f" {_norm(paper['abstract'])} ":
        return "quote is not in the abstract"
    return None


# 6. Verification Agent
async def verification_agent(llm, gaps, included, usage):
    by_id = {p["id"]: p for p in included}
    to_judge = []
    for g_index, gap in enumerate(gaps):
        for e_index, ev in enumerate(gap["evidence"]):
            problem = check_quote(ev, by_id)
            ev["ok"], ev["problem"] = problem is None, problem
            if problem is None:
                to_judge.append(
                    {
                        "key": f"{g_index}.{e_index}",
                        "claim": ev.get("claim", ""),
                        "abstract": by_id[ev["paper_id"]]["abstract"][:2500],
                    }
                )
    if to_judge:
        out = await llm.json(
            "For each item decide if the abstract really supports the claim. Be strict.\n"
            f"Items: {json.dumps(to_judge, ensure_ascii=False)}\n"
            'Return {"verdicts":[{"key":"0.0","supported":true,"reason":"..."}]}',
            usage,
        )
        verdicts = {str(v.get("key")): v for v in _dicts(out.get("verdicts"))}
        for item in to_judge:
            g_index, e_index = map(int, item["key"].split("."))
            verdict = verdicts.get(item["key"], {})
            if verdict.get("supported") is not True:
                ev = gaps[g_index]["evidence"][e_index]
                ev["ok"] = False
                ev["problem"] = str(verdict.get("reason", "verifier gave no verdict"))
    for gap in gaps:
        gap["status"] = "supported" if gap["evidence"] and all(e["ok"] for e in gap["evidence"]) else "flagged"
    return gaps


def support_stats(gaps):
    evidence = [e for g in gaps for e in g["evidence"]]
    return {
        "gaps": len(gaps),
        "supported_gaps": sum(g.get("status") == "supported" for g in gaps),
        "citations": len(evidence),
        "valid_citations": sum(bool(e.get("ok")) for e in evidence),
    }


# Comparison ke liye: ek hi LLM call, wahi papers
async def single_llm_baseline(llm, run, included, usage):
    out = await llm.json(
        "Review these papers and propose up to 4 research gaps. Each needs evidence with an exact quote "
        "from an abstract.\n"
        f"Research question: {run['question']}\n"
        f"Papers: {_papers_block(included)}\nReturn {GAP_FORMAT}",
        usage,
    )
    return clean_gaps(out)
