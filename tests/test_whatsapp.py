"""Unit tests for orvima.whatsapp with mocked session."""

from __future__ import annotations

from types import SimpleNamespace

from orvima import whatsapp


class _FakeSession:
    def status(self) -> dict:
        return {"connected": True, "user": "me"}

    def chats(self, limit: int = 50, unread_only: bool = False):
        return [
            SimpleNamespace(
                id="c1",
                name="Alice",
                is_group=False,
                unread=1,
                pinned=True,
                last_message="hi",
                last_timestamp=123,
            )
        ]

    def resolve_recipient(self, chat: str):
        return ("c1", "Alice")

    def messages(self, chat_id: str, limit: int = 50):
        return [
            SimpleNamespace(
                id="m1",
                chat="c1",
                author="Alice",
                text="hello",
                timestamp=124,
                from_me=False,
                kind="text",
            )
        ]

    def send(self, chat_id: str, text: str):
        return SimpleNamespace(id="m2", chat=chat_id, text=text, timestamp=125)

    def react(self, message_id: str, emoji: str | None = None) -> None:
        pass

    def close(self) -> None:
        pass


def test_whatsapp_tools(monkeypatch) -> None:
    monkeypatch.setattr(whatsapp, "_session", lambda demo=None: _FakeSession())
    st = whatsapp.whatsapp_status()
    assert st["ok"] is True and st["connected"] is True

    chats = whatsapp.whatsapp_list_chats(limit=5, unread_only=True)
    assert chats["ok"] is True and chats["chats"][0]["name"] == "Alice"

    msgs = whatsapp.whatsapp_read("Alice")
    assert msgs["ok"] is True and msgs["messages"][0]["text"] == "hello"

    sent = whatsapp.whatsapp_send("Alice", "ping")
    assert sent["ok"] is True and sent["text"] == "ping"

    reacted = whatsapp.whatsapp_react("m1", "👍")
    assert reacted["ok"] is True and reacted["emoji"] == "👍"
