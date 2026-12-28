"""Fake LLM aur fake search ke sath poora flow. Koi API key nahi chahiye."""
import time

import pytest
from fastapi.testclient import TestClient

from app import agents, main, pipeline, sources

ABSTRACT = "We study multi agent systems for review screening. Accuracy varied across the three datasets used."
GOOD = "Accuracy varied across the three datasets"


class FakeLLM:
    async def json(self, prompt, usage):
        usage["calls"] += 1
        usage["tokens"] += 100
        if "search queries" in prompt:
            return {"queries": ["multi agent review"]}
        if prompt.startswith("Screen each"):
            return {"decisions": [{"id": "P1", "decision": "include"}, {"id": "P2", "decision": "uncertain"}]}
        if prompt.startswith("Extract"):
            return {"papers": [{"id": "P1", "objective": "screening"}]}
        if prompt.startswith("Compare"):
            return {"themes": ["screening [P1]"]}
        if prompt.startswith("For each item"):
            return {"verdicts": [{"key": "0.0", "supported": True}]}
        fixed = "verifier rejected" in prompt
        quote = GOOD if fixed else "this sentence was invented by model"
        return {"gaps": [{"title": "Gap", "description": "d",
                          "evidence": [{"paper_id": "P1", "claim": "varies", "quote": quote}]}]}


async def fake_search(queries, limit):
    paper = {"abstract": ABSTRACT, "year": "2025", "authors": ["A"], "url": "u", "source": "arXiv"}
    return [{**paper, "id": "P1", "title": "One"}, {**paper, "id": "P2", "title": "Two"}], []


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(sources, "search", fake_search)
    monkeypatch.setattr(pipeline, "DATA_DIR", tmp_path)
    monkeypatch.setattr(main, "llm", FakeLLM())
    with TestClient(main.app) as c:
        yield c


def wait(client, run_id, key, value):
    for _ in range(100):
        run = client.get(f"/api/runs/{run_id}").json()
        if run[key] == value:
            return run
        time.sleep(0.02)
    raise AssertionError(run)


def test_full_flow(client):
    run_id = client.post("/api/runs", json={"question": "Do multi agent systems help reviews?"}).json()["id"]
    wait(client, run_id, "status", "awaiting_screening")
    assert client.post(f"/api/runs/{run_id}/screening", json={"decisions": {}}).status_code == 422
    client.post(f"/api/runs/{run_id}/screening", json={"decisions": {"P2": False}})
    run = wait(client, run_id, "status", "awaiting_approval")
    # pehla gap jhooti quote ke sath tha, feedback loop ne theek kiya
    assert [g["status"] for g in run["gaps"]] == ["supported"]
    assert client.get(f"/api/runs/{run_id}/export").status_code == 409
    client.post(f"/api/runs/{run_id}/approve", json={"rejected_gap_ids": []})
    assert "## Research gaps" in client.get(f"/api/runs/{run_id}/export").text
    client.post(f"/api/runs/{run_id}/baseline")
    run = wait(client, run_id, "baseline_status", "done")
    assert run["baseline"]["single"]["supported_gaps"] == 0
    assert run["baseline"]["multi"]["supported_gaps"] == 1
    assert run["baseline"]["single"]["calls"] == 1


def test_quote_check():
    papers = {"P1": {"abstract": ABSTRACT}}
    assert agents.check_quote({"paper_id": "P1", "quote": GOOD}, papers) is None
    assert agents.check_quote({"paper_id": "P9", "quote": GOOD}, papers)
    assert agents.check_quote({"paper_id": "P1", "quote": "completely made up words here"}, papers)


def test_parsers():
    xml = ('<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://x</id><title>T\n x</title>'
           "<summary>S</summary><published>2024-01-01</published><author><name>N</name></author></entry></feed>")
    assert sources.parse_arxiv(xml)[0]["title"] == "T x"
    data = {"results": [{"title": "T", "abstract_inverted_index": {"world": [1], "hello": [0]}}]}
    assert sources.parse_openalex(data)[0]["abstract"] == "hello world"
    a = {"title": "Same Title", "abstract": "a"}
    assert len(sources.merge([[a], [dict(a)]], 10)) == 1
