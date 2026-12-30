"""HTTP routes for linking the owner's phones. Only from a page this computer serves, and never from a phone."""

from __future__ import annotations

from fastapi import Depends, FastAPI, HTTPException, Request

from .api_access import is_approval_address, is_linked_phone
from .api_schemas import _require_owner
from .phone_door import Refused, door


def _at_this_computer(request: Request) -> None:
    """Only Orvima's own page may link a phone, on the addresses that the AI's own browser is kept away from.

    Not orvima.in or a page of another local program, which count as the owner's elsewhere: the AI can open those.
    """
    origin = request.headers.get("origin")
    if is_linked_phone(request) or not (origin is None or is_approval_address(origin)):
        raise HTTPException(status_code=403, detail="Phones are linked in Orvima on the computer itself.")


def register_phone_routes(app: FastAPI) -> None:
    owner = [Depends(_require_owner), Depends(_at_this_computer)]

    @app.get("/api/phones", dependencies=owner)
    def list_phones() -> dict:
        return {"ok": True, "phones": door.list_phones(), "open": door.linking()}

    @app.post("/api/phones/link", dependencies=owner)
    def link_phone() -> dict:
        """Show a code for one phone, for five minutes."""
        try:
            return {"ok": True, **door.link(app)}
        except Refused as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except OSError as exc:
            raise HTTPException(status_code=503, detail="This computer could not open the link for phones.") from exc

    @app.delete("/api/phones/link", dependencies=owner)
    def stop_linking() -> dict:
        door.stop_linking()
        return {"ok": True}

    @app.delete("/api/phones/{phone_id}", dependencies=owner)
    def remove_phone(phone_id: str) -> dict:
        """Its key stops working and its link ends at once."""
        if not door.remove(phone_id):
            raise HTTPException(status_code=404, detail="there is no such phone")
        return {"ok": True}
