"""Academic sources: arXiv (bina key) aur OpenAlex (free key)."""
import asyncio
import os
import re
import xml.etree.ElementTree as ET

import httpx

ATOM = "{http://www.w3.org/2005/Atom}"


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def parse_arxiv(xml: str) -> list[dict]:
    papers = []
    for entry in ET.fromstring(xml).findall(f"{ATOM}entry"):
        papers.append(
            {
                "title": _clean(entry.findtext(f"{ATOM}title")),
                "abstract": _clean(entry.findtext(f"{ATOM}summary")),
                "year": (entry.findtext(f"{ATOM}published") or "")[:4],
                "authors": [_clean(a.findtext(f"{ATOM}name")) for a in entry.findall(f"{ATOM}author")],
                "url": _clean(entry.findtext(f"{ATOM}id")),
                "source": "arXiv",
            }
        )
    return papers


def parse_openalex(data: dict) -> list[dict]:
    papers = []
    for work in data.get("results", []):
        # OpenAlex abstract ko word -> positions ki shakal mein deta hai
        index = work.get("abstract_inverted_index") or {}
        words = sorted((pos, word) for word, positions in index.items() for pos in positions)
        papers.append(
            {
                "title": _clean(work.get("title")),
                "abstract": _clean(" ".join(word for _, word in words)),
                "year": str(work.get("publication_year") or ""),
                "authors": [
                    (a.get("author") or {}).get("display_name", "") for a in work.get("authorships", [])
                ],
                "url": work.get("doi") or work.get("id") or "",
                "source": "OpenAlex",
            }
        )
    return papers


async def search(queries: list[str], limit: int) -> tuple[list[dict], list[str]]:
    """Returns (papers, warnings). Ek source fail ho to doosra chalta rahe."""
    per_query: list[list[dict]] = []
    warnings: list[str] = []
    key = os.getenv("OPENALEX_API_KEY")
    if not key:
        warnings.append("OPENALEX_API_KEY nahi hai, sirf arXiv search hua.")
    async with httpx.AsyncClient(timeout=60, follow_redirects=True) as client:
        for i, query in enumerate(queries):
            if key:
                try:
                    res = await client.get(
                        "https://api.openalex.org/works",
                        params={"search": query, "per_page": limit, "api_key": key},
                    )
                    res.raise_for_status()
                    per_query.append(parse_openalex(res.json()))
                except (httpx.HTTPError, ValueError) as exc:
                    # exc ko print nahi karte: URL mein API key hoti hai
                    warnings.append(f"OpenAlex fail ({type(exc).__name__}) query: {query}")
            try:
                if i:
                    await asyncio.sleep(3)  # arXiv ki rate limit
                words = re.findall(r"[A-Za-z0-9\-]+", query)[:6]
                res = await client.get(
                    "https://export.arxiv.org/api/query",
                    params={"search_query": " AND ".join(f"all:{w}" for w in words), "max_results": limit},
                )
                res.raise_for_status()
                per_query.append(parse_arxiv(res.text))
            except (httpx.HTTPError, ET.ParseError) as exc:
                warnings.append(f"arXiv fail ({type(exc).__name__}) query: {query}")
    return merge(per_query, limit), warnings


def merge(result_lists: list[list[dict]], limit: int) -> list[dict]:
    """Har result list se baari baari paper lo, duplicate titles hata do."""
    seen, merged = set(), []
    longest = max((len(r) for r in result_lists), default=0)
    for rank in range(longest):
        for results in result_lists:
            if rank >= len(results) or len(merged) >= limit:
                continue
            paper = results[rank]
            key = re.sub(r"[^a-z0-9]", "", paper["title"].lower())
            if key and paper["abstract"] and key not in seen:
                seen.add(key)
                merged.append({**paper, "id": f"P{len(merged) + 1}"})
    return merged
