"""HTTP routes for the work record. All are the owner's alone."""

from __future__ import annotations

import time

from fastapi import Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel, Field
from starlette.responses import Response

from . import lessons, step_notes, work_record
from .api_schemas import _require_owner

DAY = 86400


class ByHand(BaseModel):
    #: None takes the number back.
    minutes: float | None = Field(default=None, ge=0, le=work_record.LONGEST_MINUTES)


class Keep(BaseModel):
    on: bool


def register_work_routes(app: FastAPI) -> None:
    owner = [Depends(_require_owner)]

    def _since(days: int) -> float:
        return time.time() - days * DAY if days else 0.0

    @app.get("/api/work", dependencies=owner)
    def get_work(days: int = Query(default=30, ge=0, le=3650)) -> dict:
        """What was done in the last `days` days, newest first. 0 is everything."""
        rows = work_record.jobs(_since(days), limit=work_record.KEEP_JOBS)
        return {
            "ok": True, "keeping": work_record.keeping(), "totals": work_record.totals(rows), "jobs": rows[:200],
        }

    @app.get("/api/work/sheet", dependencies=owner)
    def get_sheet(days: int = Query(default=0, ge=0, le=3650)) -> Response:
        rows = work_record.jobs(_since(days), limit=work_record.KEEP_JOBS)
        return Response(
            work_record.spreadsheet(rows), media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="orvima-work.csv"', "Cache-Control": "no-store"},
        )

    @app.post("/api/work/keep", dependencies=owner)
    def post_keep(body: Keep) -> dict:
        work_record.keep(body.on)
        return {"ok": True, "keeping": work_record.keeping()}

    @app.get("/api/work/learned", dependencies=owner)
    def get_learned() -> dict:
        """Which AI got which kind of step right, in which app."""
        return {"ok": True, "learning": step_notes.learning(), "learned": step_notes.learned(),
                "lessons": lessons.everything()}

    @app.post("/api/work/learn", dependencies=owner)
    def post_learn(body: Keep) -> dict:
        step_notes.learn(body.on)
        return {"ok": True, "learning": step_notes.learning()}

    @app.delete("/api/work/learned", dependencies=owner)
    def delete_learned() -> dict:
        return {"ok": True, "deleted": step_notes.forget()}

    @app.post("/api/work/{job_id}", dependencies=owner)
    def post_by_hand(job_id: str, body: ByHand) -> dict:
        if not work_record.by_hand(job_id, body.minutes):
            raise HTTPException(status_code=404, detail="there is no such job")
        return {"ok": True}

    @app.delete("/api/work/{job_id}", dependencies=owner)
    def delete_one(job_id: str) -> dict:
        if not work_record.forget(job_id):
            raise HTTPException(status_code=404, detail="there is no such job")
        return {"ok": True}

    @app.delete("/api/work", dependencies=owner)
    def delete_all() -> dict:
        return {"ok": True, "deleted": work_record.forget()}
