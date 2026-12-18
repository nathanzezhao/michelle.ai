"""Ray extra-pass — command-layer paraphrases over HTTP /chat.

Ned expanded HANDLER_PROTOTYPES / CHAT_SINK_PROTOTYPES. match_command gold
pairs live in test_minilm_live.py (LIVE_EMBED=1) and test_command_layer.py.
This file locks the /chat contract: intent, action_type, routed_by.

LLM_PROVIDER=mock / INTENT_MODE=rules from conftest. Never touches live
michelle.db. subprocess is faked so quit/kill cannot reach macOS.
"""

from __future__ import annotations

import pytest

import actions
import command_layer
from conftest import chat
from llm import RETRIEVE_MISS_REPLY
from test_r1_actions import FakeSubprocess, native_action_calls


ACTION_TYPES = {"open_app", "close_app", "quit_app", "send_email"}


@pytest.fixture(autouse=True)
def fake_open(monkeypatch):
    fake = FakeSubprocess()
    monkeypatch.setattr(actions.subprocess, "run", fake.run)
    monkeypatch.setattr(actions, "_list_installed_app_names", lambda: [])
    monkeypatch.delenv("COMPOSIO_API_KEY", raising=False)
    return fake


@pytest.mark.parametrize(
    "text",
    ["send an email", "send an email for me"],
)
def test_send_email_paraphrases_are_catalog_action(client, ids, fake_open, text):
    body = chat(client, text, ids)
    assert body["engine"] == "action"
    assert body["intent"] == "ACTION"
    assert body["action_type"] == "send_email"
    assert body.get("routed_by") == "catalog"
    assert body["task_status"] == "AWAITING_INPUT"
    assert native_action_calls(fake_open) == []


def test_email_me_later_is_not_send_email(client, ids, fake_open):
    body = chat(client, "email me later", ids)
    assert body.get("action_type") != "send_email"
    assert body.get("engine") != "action"
    assert body.get("routed_by") != "catalog"
    assert native_action_calls(fake_open) == []


def test_write_an_email_for_me_is_catalog_send_email(client, ids, fake_open):
    body = chat(client, "write an email for me", ids)
    assert body["engine"] == "action"
    assert body["action_type"] == "send_email"
    assert body.get("routed_by") == "catalog"
    assert native_action_calls(fake_open) == []


@pytest.mark.parametrize(
    "text",
    ["I quit my job", "how do I open notes"],
)
def test_life_and_howto_are_not_action(client, ids, fake_open, text):
    body = chat(client, text, ids)
    assert body.get("engine") != "action"
    assert body.get("action_type") not in ACTION_TYPES
    assert native_action_calls(fake_open) == []


def test_quit_notes_is_catalog_quit_app(client, ids, fake_open):
    body = chat(client, "quit Notes", ids)
    assert body["engine"] == "action"
    assert body["action_type"] == "quit_app"
    assert body.get("routed_by") == "catalog"
    assert body["confirm_required"] is True
    assert native_action_calls(fake_open) == []


def test_quit_notes_and_calendar_is_catalog_quit_app(
    client, ids, fake_open, monkeypatch
):
    fake_open.running = ["Notes", "Safari", "Calendar"]
    monkeypatch.setattr(
        actions,
        "_list_installed_app_names",
        lambda: ["Notes", "Safari", "Calendar"],
    )
    body = chat(client, "quit notes and calendar", ids)
    assert body["engine"] == "action"
    assert body["action_type"] == "quit_app"
    assert body.get("routed_by") == "catalog"
    names = [n.lower() for n in body["resolved_params"]["app_names"]]
    assert names == ["notes", "calendar"]
    assert native_action_calls(fake_open) == []


def test_kill_notes_is_catalog_quit_app(client, ids, fake_open):
    body = chat(client, "kill notes", ids)
    assert body["engine"] == "action"
    assert body["action_type"] == "quit_app"
    assert body.get("routed_by") == "catalog"
    names = [n.lower() for n in body.get("resolved_params", {}).get("app_names", [])]
    assert names == ["notes"]
    assert native_action_calls(fake_open) == []


def test_match_command_extra_paraphrases():
    email = command_layer.match_command("send an email for me")
    assert email.get("status") == "hit"
    assert [h["handler_id"] for h in email.get("hits") or []] == ["send_email"]

    later = command_layer.match_command("email me later")
    assert later.get("status") == "miss"

    write = command_layer.match_command("write an email for me")
    assert write.get("status") == "hit"
    assert [h["handler_id"] for h in write.get("hits") or []] == ["send_email"]

    kill = command_layer.match_command("kill notes")
    assert kill.get("status") == "hit"
    assert [h["handler_id"] for h in kill.get("hits") or []] == ["quit_app"]

    job = command_layer.match_command("I quit my job")
    assert job.get("status") == "miss"

    how = command_layer.match_command("how do I open notes")
    assert how.get("status") == "miss"


def test_small_talk_is_chat(client, ids):
    body = chat(client, "the weather was nice today", ids)
    assert body["intent"] == "CHAT"
    assert body["engine"] == "chat"


def test_retrieve_miss_then_chat_unstuck(client, ids):
    miss = chat(client, "what is the teleportation policy", ids)
    assert miss["intent"] == "RETRIEVE"
    assert miss["engine"] == "retrieve"
    assert miss["sources"] == []
    assert miss["answer"].startswith(RETRIEVE_MISS_REPLY)
    nxt = chat(client, "hey", ids)
    assert nxt["intent"] == "CHAT"
    assert nxt["engine"] == "chat"


def test_keep_in_mind_is_remember(client, ids):
    body = chat(client, "keep in mind that my dog is named Waffles", ids)
    assert body["intent"] == "REMEMBER"
    assert body.get("engine") != "action"


def test_blank_and_oversize_rejected(client, ids):
    import main

    blank = chat(client, "   ", ids)
    assert blank["answer"] == "Please type a message first."
    assert "intent" not in blank

    n = main.MAX_MESSAGE_CHARS + 1
    huge = chat(client, "x" * n, ids)
    assert "too long" in huge["answer"]
    assert "intent" not in huge
