"""HTTP routes for the sun by the edge of the screen. The owner's alone, and only inside Orvima's Windows app."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict

from . import sun
from .api_schemas import _require_owner

#: The Windows app, which has the sun, while it runs. Anywhere else these routes have nothing to act on.
host: Any = None


class Choices(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    sun: bool | None = None
    drawing: bool | None = None
    voice: bool | None = None
    hole: bool | None = None
    motion: bool | None = None
    key: bool | None = None
    in_shares: bool | None = None
    cursor: bool | None = None


class Drawing(BaseModel):
    act: Literal["pen", "board", "clear"]


def register_sun_routes(app: FastAPI) -> None:
    owner = [Depends(_require_owner)]

    def _here() -> Any:
        if host is None:
            raise HTTPException(status_code=409, detail="The sun is part of Orvima's app for Windows.")
        return host

    def _now(chosen: dict[str, Any]) -> dict:
        return {"ok": True, "here": host is not None, "settings": {k: chosen[k] for k in sun.DEFAULTS},
                "key_taken": bool(getattr(host, "key_taken", False))}

    @app.get("/api/sun", dependencies=owner)
    def get_sun() -> dict:
        return _now(sun.settings())

    @app.post("/api/sun", dependencies=owner)
    def change_sun(body: Choices) -> dict:
        _here()
        return _now(sun.change(**body.model_dump(exclude_none=True)))

    @app.post("/api/sun/draw", dependencies=owner)
    def draw(body: Drawing) -> dict:
        """Give the person a pen, or wipe the drawing off. The page never sends what is drawn."""
        try:
            _here().draw(body.act)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"ok": True}
