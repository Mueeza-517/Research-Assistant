import asyncio

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from . import pipeline
from .llm import LLM

load_dotenv()
app = FastAPI(title="Multi-Agent Literature Review")
llm = LLM()
TASKS: set = set()


def background(coro):
    task = asyncio.create_task(coro)
    TASKS.add(task)
    task.add_done_callback(TASKS.discard)


class NewRun(BaseModel):
    question: str = Field(min_length=10, max_length=500)
    include_criteria: str = Field("", max_length=1000)
    exclude_criteria: str = Field("", max_length=1000)
    max_papers: int = Field(15, ge=3, le=40)
    use_verification: bool = True


class Screening(BaseModel):
    decisions: dict[str, bool]


class Approval(BaseModel):
    rejected_gap_ids: list[str] = []


def get_run(run_id: str, status: str | None = None) -> dict:
    run = pipeline.load(run_id)
    if not run:
        raise HTTPException(404, "Run nahi mila")
    if status and run["status"] != status:
        raise HTTPException(409, f"Run ka status '{run['status']}' hai, '{status}' chahiye")
    return run


@app.post("/api/runs")
async def create_run(body: NewRun):
    run = pipeline.new_run(body.model_dump())
    background(pipeline.start(llm, run))
    return run


@app.get("/api/runs/{run_id}")
async def read_run(run_id: str):
    return get_run(run_id)


@app.post("/api/runs/{run_id}/screening")
async def screening(run_id: str, body: Screening):
    run = get_run(run_id, "awaiting_screening")
    pending = [p for p in run["papers"] if p["decision"] == "uncertain"]
    if any(p["id"] not in body.decisions for p in pending):
        raise HTTPException(422, "Har uncertain paper ka decision dein")
    for p in pending:
        p["decision"] = "include" if body.decisions[p["id"]] else "exclude"
        p["reason"] += " (human decision)"
    run["status"], run["stage"] = "running", "extraction"
    pipeline.save(run)
    background(pipeline.analyse(llm, run))
    return run


@app.post("/api/runs/{run_id}/approve")
async def approve(run_id: str, body: Approval):
    run = get_run(run_id, "awaiting_approval")
    run["gaps"] = [g for g in run["gaps"] if g["id"] not in body.rejected_gap_ids]
    run["status"], run["stage"] = "done", "done"
    pipeline.save(run)
    return run


@app.post("/api/runs/{run_id}/baseline")
async def run_baseline(run_id: str):
    run = get_run(run_id, "done")
    if run["baseline_status"] != "running":
        run["baseline_status"] = "running"
        background(pipeline.baseline(llm, run))
    return run


@app.get("/api/runs/{run_id}/export", response_class=PlainTextResponse)
async def export(run_id: str):
    run = get_run(run_id, "done")
    return PlainTextResponse(
        pipeline.to_markdown(run),
        media_type="text/markdown",
        headers={"Content-Disposition": "attachment; filename=literature-review.md"},
    )
