import asyncio
import copy
import threading
import unittest
from unittest.mock import AsyncMock, Mock, patch

import bot
from core import telegram_limits as limits
from features import auto, anime_autolinks
from ui import formatting


class PrivateRules(unittest.TestCase):
    def test_preserve_owner_labels_and_retry_only_rejected_styles(self):
        rows = [[{"text": label, "callback_data": "p_open:1", "_user_button_text": True}]
                for label in ("Back", "Cancel", "MiXeD " * 9)]
        rows.append([bot.btn("Back", "post")])
        payload = {"chat_id": 98271, "text": "Drafts\n\nChoose a saved draft to continue editing your post.",
                   "reply_markup": bot.kb(rows)}
        calls = []

        def send(method, data):
            calls.append(copy.deepcopy(data["reply_markup"]["inline_keyboard"]))
            return {"ok": False, "error_code": 400, "description": "BUTTON_STYLE_INVALID"}

        with patch.object(bot, "ADMIN_IDS", {98271}), patch.object(bot, "_telegram_request", send):
            bot.tg("sendMessage", payload)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][-1][0]["style"], "primary")
        self.assertNotIn("style", calls[1][-1][0])
        for keyboard in calls:
            self.assertEqual([row[0]["text"] for row in keyboard[:-1]], ["Back", "Cancel", "MiXeD " * 9])
            self.assertTrue(all(set(row[0]) == {"text", "callback_data"} for row in keyboard[:-1]))
        with patch.object(bot, "ADMIN_IDS", {98271}), patch.object(bot, "_telegram_request",
                return_value={"ok": False, "description": "timeout"}) as request:
            bot.tg("sendMessage", payload)
            self.assertEqual(request.call_count, 1)

    def test_internal_chrome(self):
        for label in ("Layout", "Save Template", "New Broadcast", "New Destination", "Destinations", "Embed Media"):
            self.assertEqual(formatting.button_label("✚ " + label), formatting.small_caps(label))
        self.assertEqual(formatting.button_label("Add Chat"), "✚ ᴀᴅᴅ ᴄʜᴀᴛ")
        self.assertNotIn("✨", formatting.panel("Details\n\n✨ Saved."))
        self.assertIn("✨", formatting.prompt("Saved."))

    def test_batch_cleanup_preserves_panel_and_rejected_ids(self):
        calls = []
        def send(method, payload):
            self.assertEqual(method, "deleteMessages")
            calls.append(payload["message_ids"])
            return {"ok": len(calls) != 2}
        failed = limits.cleanup_private(send, 40, [None, 0, -1, "bad", *range(1, 207), 2], keep=206)
        self.assertEqual(list(map(len, calls)), [100, 100, 5])
        self.assertEqual(sum(calls, []), list(range(1, 206)))
        self.assertEqual(failed, calls[1])

    def test_adapter_shares_repeated_deadlines(self):
        db = Mock()
        db.find.return_value = []
        now = [100]
        gate = limits.Deadlines(db, lambda: now[0])
        times = []
        def send():
            times.append(now[0])
            if len(times) < 3:
                return {"ok": False, "error_code": 429, "parameters": {"retry_after": len(times) * 77}}
            return {"ok": True}
        with patch.object(limits, "gate", gate), patch.object(limits.time, "sleep",
                side_effect=lambda delay: now.__setitem__(0, now[0] + delay)):
            self.assertTrue(limits.retry(send)["ok"])
        self.assertEqual(times, [100, 177, 331])
        self.assertEqual(db.update_one.call_count, 2)
        db.update_one.assert_called_with({"_id": "bot"}, {"$max": {"until": 331}}, upsert=True)

    def test_async_cancellation_wakes_waiter(self):
        event = threading.Event()
        gate = limits.Deadlines()
        gate.defer("mtproto", 300)
        def wake(token, seconds):
            self.assertIs(token, event)
            token.set()
            return True
        with limits.cancellable(event), patch.object(gate, "wait_event", wake):
            with self.assertRaises(limits.OperationCancelled):
                asyncio.run(gate.wait_async("mtproto"))

    def test_parallel_checks_reuse_shared_destination(self):
        barrier = threading.Barrier(2, timeout=3)
        calls = []
        def tg(method, data):
            calls.append((method, data.get("chat_id")))
            if method == "getChatMember":
                barrier.wait()
            return {"ok": True, "result": {"id": 5, "type": "channel", "status": "administrator"}}
        cfg = {"processing": [-10, -20], "delivery": [-20]}
        with patch.dict("os.environ", BOT_TOKEN="test"), patch.object(anime_autolinks, "_read_settings"), \
                patch.object(anime_autolinks, "check_peers", AsyncMock()):
            result = auto._validate_configuration(tg, cfg)
        self.assertEqual(result["change_destinations"], [-10, -20])
        self.assertCountEqual(calls, [("getMe", None), ("getChatMember", -10),
                                     ("getChat", -20), ("getChatMember", -20)])

    def test_literal_editor_panels_have_a_heading_and_meaningful_body(self):
        import ast
        import html
        from pathlib import Path
        tree = ast.parse(Path(bot.__file__).read_text(encoding="utf-8"))
        checked = 0
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or getattr(node.func, "id", "") not in {
                    "edit", "panel_send", "command_panel_send"} or len(node.args) < 4:
                continue
            if not isinstance(node.args[3], ast.List) or not node.args[3].elts:
                continue
            text = node.args[2]
            for arg in ([text.body, text.orelse] if isinstance(text, ast.IfExp) else [text]):
                if not isinstance(arg, ast.Constant) or not isinstance(arg.value, str):
                    continue
                rendered = formatting.panel(arg.value)
                title, _, body = rendered.partition("\n\n")
                self.assertRegex(title, r"^<b><u>.+</u></b>$", node.lineno)
                self.assertGreaterEqual(len(html.unescape(formatting.TAG.sub("", body)).strip()), 48, node.lineno)
                checked += 1
        self.assertGreater(checked, 30)

    def test_batch_cannot_delete_running_anime_report(self):
        from features import anime
        state = {"animeT_process": True, "animeT_process_message_id": 111}
        def handle(msg, tg):
            return tg("deleteMessages", {"chat_id": 98271, "message_ids": [110, 111, 112]})
        with patch.dict(anime._STATES, {98271: state}), patch.object(bot, "ADMIN_IDS", {98271}), \
                patch.object(anime, "handle_message", handle), patch.object(bot, "tg") as tg:
            bot._feature_panel_call(anime, "handle_message", {"from": {"id": 98271}}, bot.tg)
            tg.assert_called_once_with("deleteMessages", {"chat_id": 98271, "message_ids": [110, 112]})
