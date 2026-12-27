"""Cross-feature regression tests with isolated Mongo and Telegram transports."""
import asyncio
import threading
import time
from unittest.mock import Mock, patch

import pytest
from telethon.errors import FloodWaitError

import bot
from core import mongo_storage as storage, mtproto_admin, telegram_limits as limits
from core.mtproto_limits import CoordinatedClient
from features import (addadmin, allpromo, anime, change, destination_picker, fake,
                      ongoing, owner_settings, replace_media, scan)
from ui import formatting

UID = 817
CHAT = {"id": UID, "type": "private"}
OK = {"ok": True, "result": {"message_id": 99}}
LIMIT = {"ok": False, "error_code": 429, "parameters": {"retry_after": 3600}}


def callback(data):
    return {"id": "q", "from": {"id": UID}, "message": {"message_id": 42, "chat": CHAT}, "data": data}


@pytest.mark.parametrize("name,key", [
    ("bot_users", "telegram_id"), ("bot_source_keyboards", "key"),
    ("b2_post_templates", "id"), ("scan_tasks", "uid"),
])
def test_restart_routes_and_lock_fast_path(name, key):
    db = storage._MemoryDatabase()
    with patch.object(storage, "MongoClient", return_value={"db": db}), \
            patch.object(db[name], "create_index", side_effect=PermissionError) as index:
        first = storage.MongoStorage("mongodb://local", "db")
        first.db[name].insert_one({key: 42, "value": "caseSensitive"})
        index.assert_called_once_with([(key, 1)], unique=True, name=index.call_args.kwargs["name"])
        restored = storage.MongoStorage("mongodb://local", "db")
        assert restored.db[name].find_one({key: 42})["value"] == "caseSensitive"
        restored._index_lock = None
        restored.table(name)


def test_unknown_change_step_cannot_send():
    tg = Mock()
    msg = {"chat": CHAT, "from": {"id": UID}, "message_id": 1, "text": "unknown"}
    with patch.object(change, "_STATES", {UID: {"step": "retired"}}):
        assert change.handle_message(msg, tg, bool, {UID}) is False
    tg.assert_not_called()


def test_all_25_targets_retry_only_rejected_target(monkeypatch):
    targets = [{"type": "channel", "id": str(-10012345000-i)} for i in range(25)]
    draft = {"id": "d", "title": "Text", "targets": targets}
    calls = []
    def deliver(method, payload):
        target = str(payload["chat_id"])
        calls.append(target)
        if target == targets[4]["id"] and calls.count(target) == 1:
            return LIMIT
        return OK

    for key in ("builder", "send", "log_activity", "draft_save", "_builder_preview_refresh"):
        monkeypatch.setattr(bot, key, Mock(return_value=OK))
    monkeypatch.setattr(bot, "tg", deliver)
    monkeypatch.setattr(bot, "_session", lambda uid: {})
    monkeypatch.setattr(bot, "publish_payload", lambda d, target, **kw: ("sendMessage", {"chat_id": target, "text": d["title"]}))
    with patch.object(limits.time, "sleep") as sleep:
        bot._execute_publish_confirmation(UID, UID, draft)
        sleep.assert_called_once_with(3600)
    assert sorted(calls) == sorted([t["id"] for t in targets] + [targets[4]["id"]])
    calls.clear()
    draft["targets"].append({"type": "channel", "id": "-1009999999"})
    bot._execute_publish_confirmation(UID, UID, draft)
    assert not calls


@pytest.mark.parametrize("value", ("-1001234567890", "1234567890", "1001234567890", "https://t.me/c/1234567890/1"))
def test_normalized_destination(value):
    assert destination_picker.chat_reference(value) == -1001234567890


def test_fixed_back_and_label_preservation():
    rows = [[bot.btn("Back", "root")]]
    assert formatting.with_back(rows, "settings") == rows
    assert formatting.with_back(rows, direct=True) == []
    for label in ("Backup", "Fallback", "Send back later", "@ExampleBot"):
        assert not bot.btn(label, "x")["text"].startswith("❮❮")
    assert formatting.button_label("@ExampleBot") == "@ExampleBot"
    assert bot.btn("Go Back", "x")["text"].startswith("❮❮ ")
    assert bot.btn("Add media", "x")["text"].startswith("✚ ")
    assert "🎯" not in destination_picker.prompt_text(None, [])
    assert formatting.prompt("Saved.") == "<i>✨ Saved.</i>"


def test_native_title_utf16_crossing_and_inserts():
    d = {"title": "A😀&\n<B", "title_entities": [
        dict(type="bold", offset=0, length=7),
        dict(type="custom_emoji", offset=1, length=2, custom_emoji_id="123"),
        dict(type="text_link", offset=5, length=2, url='https://x.test/?a="&b'),
    ]}
    assert bot._embedded_title(d, {1: "<hr/>"}) == (
        '<p><b>A<tg-emoji emoji-id="123">😀</tg-emoji>&amp;</b></p><hr/>'
        '<p><b><a href="https://x.test/?a=&quot;&amp;b">&lt;B</a></b></p>')
    assert formatting.entity_html("abcd", [dict(type="bold", offset=0, length=3),
                                            dict(type="italic", offset=1, length=3)]) == (
        "<b>a<i>bc</i></b><i>d</i>")


def test_restart_ongoing_reuses_panel_and_title():
    tg = Mock(return_value=OK)
    with patch.object(ongoing, "_STATES", {}), patch.object(ongoing, "_load_settings",
            return_value={"destinations": [{"id": -100123456, "title": "Case & Co"}]}):
        ongoing.handle_callback(callback("ongoing:home"), tg, bool, {UID})
        assert ongoing._STATES[UID]["progress_message_id"] == 42
    method, payload = tg.call_args.args
    assert method == "editMessageText" and payload["message_id"] == 42
    assert "Case &amp; Co" in payload["text"] and "-100123456" not in payload["text"]


@pytest.mark.parametrize("feature,operation", [
    ("fake", "editMessageReplyMarkup"), ("replace", "editMessageMedia"),
    ("ongoing", "copyMessage"), ("scan", "editMessageText"), ("revert", "editMessageText"),
])
@pytest.mark.parametrize("cancel", [True, False])
def test_flood_resume_or_cancel(feature, operation, cancel, monkeypatch):
    event = threading.Event()
    attempts = []
    def tg(method, payload):
        if method == operation and payload.get("chat_id") == -10012345:
            attempts.append(payload)
            return LIMIT if len(attempts) == 1 else OK
        return OK

    def wait(seconds):
        assert seconds == 3600
        if cancel:
            event.set()
        return event.is_set()
    monkeypatch.setattr(event, "wait", wait)
    with limits.cancellable(event):
        if feature == "fake":
            state = {"token": "n", "messages": [{"chat_id": -10012345, "message_id": 2}]}
            monkeypatch.setattr(fake, "_STATES", {UID: state})
            fake.handle_callback(callback("fake:done:n"), tg, bool, {UID})
        elif feature == "replace":
            ui = Mock(tg=tg, _edit_source_permission=lambda _: (True, ""), _lookup_source_keyboard=lambda *_: None)
            batch = replace_media.Batch(panel=42, posts={(-10012345, 2): {
                "chat_id": -10012345, "message_id": 2, "media": {"type": "photo", "media": "fileId"}, "reply_markup": None}})
            replace_media._apply(ui, UID, batch)
            assert bool(batch.posts) == cancel
        elif feature == "ongoing":
            state = {"source_chat_id": UID, "source_message_id": 9, "button": {"text": "Join Me"},
                     "destinations": [{"id": -10012345, "title": "Test"}]}
            ongoing._finish_publish(tg, UID, state, "https://t.me/test")
        else:
            record = {"message": {"text": "https://t.me/OldName"}, "source_chat": -10012345,
                      "source_mid": 2, "edited": feature == "revert"}
            state = {"panel_id": 42, "records": [record], "mapping": {"oldname": "NewName"}, "usernames": ["OldName"]}
            monkeypatch.setattr(scan, "_STATES", {UID: state})
            monkeypatch.setattr(scan, "_STORAGE", None)
            monkeypatch.setattr(scan, "_can_edit", lambda *_: (True, ""))
            scan.handle_callback(callback("scan:revert" if feature == "revert" else "scan:confirm"), tg, bool, {UID})
    assert len(attempts) == (1 if cancel else 2)
    assert attempts[0] == attempts[-1]


def test_nested_http_wait_wakes_on_cancel():
    gate = limits.Deadlines()
    event, waiting = threading.Event(), threading.Event()
    transport = Mock()
    transport.post.return_value.status_code = 429
    transport.post.return_value.json.return_value = LIMIT
    def wait(ev, delay):
        waiting.set()
        return ev.wait(delay)
    gate.wait_event = wait
    def run():
        with pytest.raises(limits.OperationCancelled):
            limits.retry(lambda: limits.post(transport, "send"), cancel_event=event)
    with patch.object(limits, "gate", gate):
        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        assert waiting.wait(2)
        event.set()
        worker.join(2)
        assert not worker.is_alive()
        transport.post.assert_called_once()


def test_cancel_interrupts_mtproto_worker(monkeypatch):
    waiting, stopped = threading.Event(), threading.Event()
    gate = limits.Deadlines()
    monkeypatch.setattr(limits, "gate", gate)
    async def reject(*args, **kwargs):
        raise FloodWaitError(request=None, capture=3600)
    async def promote(*args):
        try:
            await CoordinatedClient._call(object.__new__(CoordinatedClient), None, object())
        finally:
            stopped.set()
    async def wait(scope):
        if gate.remaining(scope):
            waiting.set()
            await asyncio.sleep(3600)
    monkeypatch.setattr(CoordinatedClient.__bases__[0], "_call", reject)
    monkeypatch.setattr(gate, "wait_async", wait)
    monkeypatch.setattr(mtproto_admin, "_promote", promote)
    monkeypatch.setattr(addadmin, "_COLLECTION", storage._MemoryCollection())
    monkeypatch.setattr(addadmin, "_STATES", {})
    tg = Mock(return_value=OK)
    addadmin._start_promotion(tg, UID, {"chat_id": -100123, "user_ids": ["alpha_user"]})
    try:
        assert waiting.wait(2)
        assert gate.remaining("mtproto") > 3500
    finally:
        addadmin._state_pop(UID)
    assert stopped.wait(2)
    assert UID not in addadmin._RUNNING


def test_scan_timer_edits_restored_report(monkeypatch):
    db = storage._MemoryDatabase()
    db["scan_tasks"].insert_one({"uid": UID, "created_at": time.time(), "expires_at": time.time()+100,
        "panel_id": 42, "step": "done", "mapping": {"oldname": "NewName"}, "records": [
            {"failed": True, "source_chat": -10012345, "source_mid": 2, "message": {"text": "t.me/OldName"}}]})
    tg = Mock(return_value=OK)
    monkeypatch.setattr(scan, "_RETRY_TG", tg)
    monkeypatch.setattr(scan, "_STORAGE", None)
    monkeypatch.setattr(scan, "_STATES", {})
    monkeypatch.setattr(scan, "_can_edit", lambda *_: (True, ""))
    with patch.object(scan.threading, "Timer") as timer:
        scan.set_storage(db)
        scan._retry_failed(*timer.call_args.kwargs["args"])
    method, payload = tg.call_args.args
    assert method == "editMessageText" and payload["message_id"] == 42
    assert payload["text"].startswith("<u><b>") and "scan:mapping" in str(payload)
    assert all(call.args[0] != "sendMessage" for call in tg.call_args_list)
    assert db["scan_tasks"].find_one({"uid": UID})["records"][0]["edited"]


def test_picker_rejection_keeps_settings_and_receives_explicit_reason():
    state = {"field": "post_chat", "request_ids": {"channel": 51, "group": 52}}
    with pytest.raises(ValueError, match="Select a channel"):
        owner_settings.select_chat(Mock(), UID, state, {"chat_shared": {"chat_id": -123, "request_id": 52}})


def test_promo_picker_edits_one_message_and_rejects_private_ids(monkeypatch):
    calls = []
    def tg(method, payload):
        calls.append((method, payload))
        return {"ok": True, "result": {"message_id": len(calls)}}
    monkeypatch.setattr(allpromo, "_STATES", {})
    def message(**payload):
        allpromo.handle_message({"from": {"id": UID}, "chat": CHAT, **payload}, tg, bool, {UID})
    message(text="/allpromo")
    state = allpromo._STATES[UID]
    assert calls[1][1]["text"] == destination_picker.OPENING
    assert "reply_markup" not in calls[0][1]
    for kind, target in (("group", -100000001), ("channel", -100000002), ("channel", 12)):
        message(chat_shared={"request_id": state["request_ids"][kind], "chat_id": target})
    assert state["destinations"] == [-100000001, -100000002]
    assert [p["message_id"] for m, p in calls if m == "editMessageText"] == [1, 1]
    message(text="Confirm")
    assert state["step"] == "message"
    assert ("deleteMessage", {"chat_id": UID, "message_id": 2}) in calls


def test_idle_cleanup_queries_only_once(monkeypatch):
    monkeypatch.setattr(bot, "_IDLE_QUEUES", set())
    for module in (change, anime):
        collection = Mock()
        collection.find.return_value = []
        monkeypatch.setattr(module, "_QUEUE_ITEMS_COLLECTION", collection)
        monkeypatch.setattr(module, "_STATES", {})
    for _ in range(50):
        assert bot._task_panels(UID) == set()
    for module in (change, anime):
        module._QUEUE_ITEMS_COLLECTION.find.assert_called_once()


def test_unconfirmed_ongoing_copy_does_not_replay_success_or_timeout():
    state = {"source_chat_id": UID, "source_message_id": 9, "button": {"text": "Join Me"},
             "destinations": [{"id": -10012345}, {"id": -10012346}, {"id": -10012347}]}
    sent = []
    def tg(method, payload):
        if method == "copyMessage":
            sent.append(payload["chat_id"])
            if len(sent) == 2:
                raise TimeoutError()
            if len(sent) == 3:
                return {"ok": False, "error_code": 403}
        return OK
    for _ in range(2):
        ongoing._finish_publish(tg, UID, state, "https://t.me/test")
    assert sent == [-10012345, -10012346, -10012347, -10012347]


def test_http_get_checks_before_request():
    http = Mock()
    with pytest.raises(limits.OperationCancelled):
        limits.get(http, "file", check=Mock(side_effect=limits.OperationCancelled))
    http.get.assert_not_called()


def test_ongoing_denies_nonowner_even_if_legacy_check_allows():
    tg = Mock()
    ongoing.handle_callback(callback("ongoing:home"), tg, lambda uid: True, set())
    tg.assert_not_called()


def test_static_pages_have_meaningful_copy_without_data_or_filler():
    import re
    for page, (_, template, _) in bot.PAGE_TEXT_DEFINITIONS.items():
        body = template.partition("\n")[2]
        visible = re.sub(r"<[^>]+>|━+|─+|\{[^}]+\}", "", body).strip()
        assert len(visible) >= 48, (page, visible)
