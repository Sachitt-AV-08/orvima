"""HTTP routes for live runs, standing jobs, the inbox and memory. All are the owner's alone."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from . import live, standing
from .api_schemas import _require_owner


class Words(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    #: From a microphone: it can stop, pause and steer, but not approve.
    spoken: bool = False


class NewJob(BaseModel):
    when: str = Field(min_length=1, max_length=100)
    goal: str = Field(min_length=1, max_length=4000)
    uses: list[Literal["mail", "browser"]] = []


def register_live_routes(app: FastAPI) -> None:
    owner = [Depends(_require_owner)]

    def _run(run_id: str) -> live.LiveRun:
        found = live.find(run_id)
        if found is None:
            raise HTTPException(status_code=404, detail=f"unknown run {run_id!r}")
        return found

    def _must(found: Any) -> dict:
        if not found:
            raise HTTPException(status_code=404, detail="there is no such thing")
        return {"ok": True}

    def _checked(make: Any, *args: Any, **options: Any) -> Any:
        try:
            return make(*args, **options)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/live", status_code=201, dependencies=owner)
    def post_live(body: Words) -> dict:
        return {"ok": True, "run": _checked(live.start, body.text, gate=app.state.get_gate()).public()}

    @app.get("/api/live", dependencies=owner)
    def list_live() -> dict:
        return {"ok": True, "runs": [r.public() for r in live.recent()]}

    @app.get("/api/live/{run_id}", dependencies=owner)
    def get_live(run_id: str) -> dict:
        return {"ok": True, "run": _run(run_id).public()}

    @app.post("/api/live/{run_id}/say", dependencies=owner)
    def say_live(run_id: str, body: Words) -> dict:
        return {"ok": True, "run": _run(run_id).say(body.text, spoken=body.spoken)}

    @app.post("/api/live/{run_id}/{what}", dependencies=owner)
    def steer_live(run_id: str, what: Literal["stop", "pause", "resume"]) -> dict:
        found = _run(run_id)
        getattr(found, what)()
        return {"ok": True, "run": found.public()}

    @app.get("/api/standing", dependencies=owner)
    def list_standing() -> dict:
        return {"ok": True, "jobs": standing.jobs()}

    @app.post("/api/standing", status_code=201, dependencies=owner)
    def post_standing(body: NewJob) -> dict:
        return {"ok": True, "job": _checked(standing.add_job, body.when, body.goal, body.uses)}

    @app.delete("/api/standing/{job_id}", dependencies=owner)
    def delete_standing(job_id: int) -> dict:
        return _must(standing.remove_job(job_id))

    @app.post("/api/standing/{job_id}/{what}", dependencies=owner)
    def change_standing(job_id: int, what: Literal["pause", "resume", "run"]) -> dict:
        return _must(standing.run_soon(job_id) if what == "run" else standing.pause_job(job_id, what == "pause"))

    @app.get("/api/inbox", dependencies=owner)
    def get_inbox(everything: bool = False) -> dict:
        return {"ok": True, "news": standing.news(everything=everything)}

    @app.post("/api/inbox/{news_id}/read", dependencies=owner)
    def read_news(news_id: int) -> dict:
        return _must(standing.mark_read(news_id))

    @app.get("/api/memory", dependencies=owner)
    def get_memory() -> dict:
        return {"ok": True, "facts": standing.facts()}

    @app.post("/api/memory", status_code=201, dependencies=owner)
    def post_memory(body: Words) -> dict:
        return {"ok": True, "fact": _checked(standing.remember, body.text)}

    @app.delete("/api/memory/{fact_id}", dependencies=owner)
    def delete_memory(fact_id: int) -> dict:
        return _must(standing.forget(fact_id))
