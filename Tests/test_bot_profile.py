import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import Mock, patch

import bot
from core.mongo_storage import _MemoryCollection


class BotProfileTests(unittest.TestCase):
    def test_midnight_ist(self):
        now = datetime(2026, 12, 27, 18, 29, 59, tzinfo=timezone.utc)
        self.assertEqual(bot._next_bot_profile_refresh(now), now + timedelta(seconds=1))
        self.assertEqual(bot._next_bot_profile_refresh(now + timedelta(seconds=1)),
                         now + timedelta(seconds=1, days=1))

    def test_cache_restart_failure_refresh_and_navigation(self):
        uid = 7
        store = _MemoryCollection()
        profile = {"id": 12, "is_bot": True, "first_name": "Lexi & <Mix> ✨",
                   "last_name": "Bot", "username": "LexiMixBot"}
        response = {"ok": True, "result": profile}
        heading = ('<u><b>Mᴀɴᴀɢᴇ ʙᴏᴛ</b></u>\n\n<i>Name: <a href="https://t.me/LexiMixBot">'
                   'Lexi &amp; &lt;Mix&gt; ✨ Bot</a></i>')
        calls = []

        def request(method, payload):
            calls.append((method, payload))
            return response if method == "getMe" else {"ok": True, "result": {"message_id": 77}}

        with (
            patch.object(bot, "BOT_ID", "12"),
            patch.object(bot, "_BOT_PROFILE_INITIALIZED", False),
            patch.object(bot, "_BOT_MENTION_CACHE", None),
            patch.object(bot, "supabase", Mock(raw_db={"bot_profiles": store})),
            patch.object(bot, "_schedule_bot_profile_refresh") as schedule,
            patch.object(bot, "_telegram_request", side_effect=request),
            patch.object(bot, "ADMIN_IDS", {uid}),
            patch.object(bot, "_active_panel_for_chat", return_value=None),
            patch.object(bot, "_remember_panel"),
            patch.object(bot, "_track_transient"),
        ):
            self.assertEqual(bot.tg("getMe", {}), response)
            self.assertEqual(bot.tg("getMe", {}), response)
            self.assertEqual(calls, [("getMe", {})])
            schedule.assert_called_once()
            bot._BOT_PROFILE_INITIALIZED = False
            bot._BOT_MENTION_CACHE = None
            self.assertEqual(bot.tg("getMe", {}), response)
            self.assertEqual(calls, [("getMe", {})])
            text = bot._page_text("admin_root")
            self.assertTrue(text.startswith(heading + "\n\n"))
            rows = [[bot.btn("Settings", "settings")]]
            bot.send(uid, text, rows)
            bot.edit(uid, 77, text, rows, uid=uid)
            self.assertEqual(calls[-2][0], "sendMessage")
            self.assertEqual(calls[-1][0], "editMessageText")
            self.assertEqual(calls[-2][1]["text"], calls[-1][1]["text"])
            self.assertTrue(calls[-1][1]["text"].startswith(heading + "\n\n"))
            for _, payload in calls[-2:]:
                self.assertEqual(payload["link_preview_options"], {"is_disabled": True})
            self.assertEqual(bot._page_text("user_root"), text)
            self.assertTrue(text.endswith("<i>Choose a feature to build, edit or publish a Telegram post.</i>"))
            bot.settings_menu(uid, uid, mid=77)
            settings = calls[-1][1]
            self.assertEqual(settings["text"], heading.replace("Mᴀɴᴀɢᴇ ʙᴏᴛ", "Sᴇᴛᴛɪɴɢs") +
                             "\n\n<i>Select a feature to review its defaults and delivery settings.</i>")
            self.assertTrue(settings["link_preview_options"]["is_disabled"])
            self.assertEqual(bot._page_key(settings["text"]), "BOTSETTINGS")
            response = {"ok": False, "description": "unavailable"}
            bot._daily_bot_profile_refresh()
            self.assertEqual(bot.tg("getMe", {})["result"], profile)
            self.assertEqual(store.find_one({"_id": 12})["profile"], profile)
            response = {"ok": True, "result": dict(profile, first_name="Renamed Bot")}
            bot._daily_bot_profile_refresh()
            self.assertEqual(bot.tg("getMe", {}), response)
            self.assertEqual(store.find_one({"_id": 12})["profile"], response["result"])
            self.assertEqual(sum(method == "getMe" for method, _ in calls), 3)

    def test_aiogram_identity_uses_same_cache(self):
        import asyncio
        from aiogram.methods import GetMe
        profile = {"id": 12, "is_bot": True, "first_name": "Lexi", "username": "LexiBot"}
        fetch = Mock()
        with patch.object(bot, "_bot_profile", return_value={"ok": True, "result": profile}):
            result = asyncio.run(bot._aiogram_bot_profile(fetch, None, GetMe()))
        self.assertEqual(result.username, "LexiBot")
        fetch.assert_not_called()
