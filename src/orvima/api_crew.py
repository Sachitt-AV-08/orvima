"""HTTP routes for split requests and the model pool.

Approvals need nothing new: browser tasks appear in ``/api/approvals`` and PC
and phone ones in ``/api/device/approvals``, as they do for single runs.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, Field

from . import crew, pool
from .api_schemas import _require_owner
from .planner import PlannerReplyError
from .pool import shared_pool
from .task_call import for_owner


class CrewRequest(BaseModel):
    goal: str = Field(min_length=1, max_length=4000)
    #: The split, when the caller has already made or edited one.
    tasks: list[dict[str, Any]] | None = None
    max_steps: int = Field(default=25, ge=1, le=30)


class NewKey(BaseModel):
    key: str = Field(min_length=8, max_length=400, pattern=r"^\S+$")


def register_crew_routes(app: FastAPI, store: Any, judge: Callable[[str], None]) -> None:
    owner = [Depends(_require_owner)]

    def _find(crew_id: str) -> crew.Crew:
        found = crew.find(crew_id)
        if found is None:
            raise HTTPException(status_code=404, detail=f"unknown crew {crew_id!r}")
        return found

    @app.get("/api/models", dependencies=owner)
    def get_models() -> dict:
        return {"ok": True, "models": shared_pool().status()}

    def _service(name: str) -> None:
        if name not in pool.SERVICE_NAMES:
            raise HTTPException(status_code=404, detail=f"unknown service {name!r}")

    @app.get("/api/keys", dependencies=owner)
    def get_keys() -> dict:
        """Which free AI services have a key. The keys themselves are never sent."""
        return {
            "ok": True,
            "services": [
                {"name": s.name, "title": s.title, "get": s.get, "saved": bool(pool.saved_key(s))}
                for s in pool.SERVICES
            ],
        }

    @app.post("/api/keys/{name}", dependencies=owner)
    def post_key(name: str, body: NewKey) -> dict:
        _service(name)
        pool.save_key(name, body.key)
        why = pool.try_key(name)
        return {"ok": True, "works": not why, "why": why}

    @app.delete("/api/keys/{name}", dependencies=owner)
    def delete_key(name: str) -> dict:
        _service(name)
        pool.remove_key(name)
        return {"ok": True}

    @app.post("/api/crew", status_code=201, dependencies=owner)
    def post_crew(body: CrewRequest) -> dict:
        models = shared_pool()
        if not models:
            raise HTTPException(status_code=409, detail="no AI keys saved. Add one with: orvima keys add gemini")
        try:
            tasks = crew.read_plan(body.tasks) if body.tasks else None
            made = crew.Crew(
                body.goal, pool=models, store=store, gate=app.state.get_gate(), judge=judge, tasks=tasks,
                max_steps=body.max_steps, caller=for_owner(body.goal),
            )
        except (PlannerReplyError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, "crew": crew.remember(made).start().public()}

    @app.get("/api/crew", dependencies=owner)
    def list_crews() -> dict:
        return {"ok": True, "crews": [c.public() for c in crew.recent()]}

    @app.get("/api/crew/{crew_id}", dependencies=owner)
    def get_crew(crew_id: str) -> dict:
        return {"ok": True, "crew": _find(crew_id).public()}

    @app.delete("/api/crew/{crew_id}", dependencies=owner)
    def cancel_crew(crew_id: str) -> dict:
        found = _find(crew_id)
        found.cancel()
        return {"ok": True, "crew": found.public()}
