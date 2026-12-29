"""HTTP routes for meetings with Nila. All are the owner's alone, except the empty page."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from starlette.responses import HTMLResponse, PlainTextResponse, Response

from . import meeting, nila_calls
from .api_schemas import _require_owner

PAGE = Path(__file__).with_name("meeting.html")
MAX_SOUND = 4 * 1024 * 1024
#: A yes is given on this page, so no other site may show it inside its own. The same as Orvima Chat.
HEADERS = {
    "Content-Security-Policy": "frame-ancestors 'none'", "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer", "Cache-Control": "no-cache",
}


class NewMeeting(BaseModel):
    title: str = Field(default="", max_length=200)


class Words(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class NoteChange(BaseModel):
    act: Literal["remove", "edit", "tick"]
    text: str = Field(default="", max_length=1000)


class Slides(BaseModel):
    at: int | None = None
    close: bool = False


class NewDraft(BaseModel):
    task_id: str = Field(max_length=20)


class DraftChange(BaseModel):
    act: Literal["send", "save", "drop", "edit"]
    to: str | None = Field(default=None, max_length=200)
    subject: str | None = Field(default=None, max_length=300)
    body: str | None = Field(default=None, max_length=20000)


class NewCall(BaseModel):
    link: str = Field(min_length=1, max_length=8000)
    title: str = Field(default="", max_length=200)
    at: float | None = None


class NewServer(BaseModel):
    url: str = Field(max_length=300)
    key: str = Field(max_length=300)


class CalendarChange(BaseModel):
    address: str | None = Field(default=None, max_length=2048)
    on: bool | None = None


def register_meeting_routes(app: FastAPI) -> None:
    owner = [Depends(_require_owner)]

    def _find(meeting_id: str) -> meeting.Meeting:
        found = meeting.find(meeting_id)
        if found is None:
            raise HTTPException(status_code=404, detail="there is no such meeting")
        return found

    def _do(found: meeting.Meeting, what: Any, *args: Any, **options: Any) -> dict:
        try:
            result = what(*args, **options)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="there is no such thing in this meeting") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"ok": True, **(result or {}), "meeting": found.public()}

    # Online meetings have their own address, outside /api/meeting, so a linked phone cannot reach the server's key.
    def _online(what: Any, *args: Any) -> dict:
        try:
            what(*args)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="there is no such meeting") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except nila_calls.ServerTrouble as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {"ok": True, **nila_calls.shown()}

    @app.get("/api/nila-calls", dependencies=owner)
    def list_calls() -> dict:
        return {"ok": True, **nila_calls.shown()}

    @app.post("/api/nila-calls", status_code=201, dependencies=owner)
    def new_call(body: NewCall) -> dict:
        done = _online(nila_calls.plan, body.link, body.title, body.at)
        threading.Thread(target=nila_calls.go, daemon=True).start()
        return done

    @app.post("/api/nila-calls/server", dependencies=owner)
    def set_server(body: NewServer) -> dict:
        return _online(nila_calls.save_server, body.url, body.key)

    @app.delete("/api/nila-calls/server", dependencies=owner)
    def remove_server() -> dict:
        return _online(nila_calls.forget_server)

    @app.post("/api/nila-calls/calendar", dependencies=owner)
    def set_calendar(body: CalendarChange) -> dict:
        if body.address:
            _online(nila_calls.add_calendar, body.address)
        return _online(nila_calls.use_calendar, body.on) if body.on is not None else _online(lambda: None)

    @app.delete("/api/nila-calls/{call_id}", dependencies=owner)
    def cancel_call(call_id: str) -> dict:
        return _online(nila_calls.cancel, call_id)

    @app.get("/meeting", include_in_schema=False)
    def meeting_page() -> Response:
        try:
            return HTMLResponse(PAGE.read_text(encoding="utf-8"), headers=HEADERS)
        except OSError:
            return PlainTextResponse("The meeting page is not in this copy of Orvima.", 503, HEADERS)

    @app.post("/api/meeting", status_code=201, dependencies=owner)
    def new_meeting(body: NewMeeting | None = None) -> dict:
        return {"ok": True, "meeting": meeting.start(body.title if body else "").public()}

    @app.get("/api/meeting", dependencies=owner)
    def list_meetings() -> dict:
        return {"ok": True, "meetings": meeting.recent()}

    @app.get("/api/meeting/{meeting_id}", dependencies=owner)
    def get_meeting(meeting_id: str, rev: int = 0) -> dict:
        """The whole meeting, or only its number when `rev` is what the caller has. A phone asks on a battery."""
        found = _find(meeting_id)
        return {"ok": True, "rev": rev} if rev and rev == found.rev else {"ok": True, "meeting": found.public()}

    @app.post("/api/meeting/{meeting_id}/heard", dependencies=owner)
    def heard(
        meeting_id: str,
        file: Annotated[UploadFile, File()],
        who: Annotated[Literal["room", "call"], Form()] = "room",
        at: Annotated[float | None, Form()] = None,
        piece: Annotated[str, Form(max_length=64)] = "",
    ) -> dict:
        found = _find(meeting_id)
        if found.status != "listening":
            raise HTTPException(status_code=409, detail="this meeting has ended")
        raw = file.file.read(MAX_SOUND + 1)
        if len(raw) > MAX_SOUND:
            raise HTTPException(status_code=413, detail="this piece of sound is too long")
        try:
            return {"ok": True, "line": found.heard(raw, who, at, piece)}
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/meeting/{meeting_id}/say", dependencies=owner)
    def say(meeting_id: str, body: Words) -> dict:
        if not body.text.strip():
            raise HTTPException(status_code=400, detail="there are no words in it")
        return {"ok": True, "line": _find(meeting_id).say(body.text)}

    @app.post("/api/meeting/{meeting_id}/notes/{note_id}", dependencies=owner)
    def change_note(meeting_id: str, note_id: str, body: NoteChange) -> dict:
        found = _find(meeting_id)
        return _do(found, found.change_note, note_id, body.act, body.text)

    @app.post("/api/meeting/{meeting_id}/slides", dependencies=owner)
    def move_slides(meeting_id: str, body: Slides) -> dict:
        found = _find(meeting_id)
        return _do(found, found.show, body.at, body.close)

    @app.post("/api/meeting/{meeting_id}/drafts", dependencies=owner)
    def new_draft(meeting_id: str, body: NewDraft) -> dict:
        found = _find(meeting_id)
        return _do(found, found.ask_draft, body.task_id)

    @app.post("/api/meeting/{meeting_id}/drafts/{draft_id}", dependencies=owner)
    def change_draft(meeting_id: str, draft_id: str, body: DraftChange) -> dict:
        found = _find(meeting_id)
        return _do(found, found.change_draft, draft_id, body.act, to=body.to, subject=body.subject, body=body.body)

    @app.post("/api/meeting/{meeting_id}/end", dependencies=owner)
    def end_meeting(meeting_id: str) -> dict:
        found = _find(meeting_id)
        return _do(found, found.end)
