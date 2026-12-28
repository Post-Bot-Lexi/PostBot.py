from unittest.mock import Mock, patch
import pytest
from features import chats, change, auto

def test_bulk_normalization_and_conflicts():
    for n in range(160):
        name, cid, url = chats.parse(f"*{n+1}. Night, Sky {n} HINDI / -100{2100000000+n} / *https://t.me/DemoBot?start=Key_{n}")
        assert name == f"night sky {n}"
        assert chats.key(name) == chats.key(f"Sky Night {n}")
        assert url.endswith(f"Key_{n}")
        assert cid == -1002100000000-n
    assert chats.key("Sky Night 2") != chats.key("Night Sky")
    db = Mock()
    db.find.return_value.limit.return_value = [{"_id": -1}, {"_id": -2}]
    with patch.object(chats, "store", db):
        assert chats.lookup("Sky Night") is None


def test_seasons_do_not_cross_or_extend():
    with patch.object(chats, "lookup", return_value={"seasons": {"1": {"expires": 0}}}), patch.object(change, "_inspect_change_source_message") as read:
        for n in (1, 2):
            assert chats.saved_details(None, 42, f"Night Sky\nSeason: {n}") is None
        read.assert_not_called()


def test_change_grid_and_count():
    messages = [{"_change_source_message_id": i, "caption": f"Episode {i//4+4}\nQuality: {q}"} for i,q in enumerate(["480p", "720p", "1080", "4K"]*3)]
    assert change._detected_plan(messages, "{04count}")[11][1:] == (3, 3)
    for bad in (messages[:-1], messages+[messages[1]], messages[:4]+messages[8:]):
        with pytest.raises(ValueError):
            change._detected_plan(bad, "{count}")


def test_last_mapped_poster_only():
    cfg = auto.policy.defaults()
    cfg.update(episode_sticker=[{"kind": "sticker"}], episode_heading_enabled=False)
    job = dict(uid=1, job_id="demo", auto_settings=cfg, configuration={"anime_destinations": [-1,-2]},
               first_episode=2, last_episode=3, cover_id="x", ongoing_route={"destinations":[{"id":-3}],
               "button":{"text":"My Label"}, "link":"https://t.me/DemoBot?start=Exact"})
    artifacts = dict(anime_text="Episode {count}", anime_entities=[], episode_text="Header", episode_entities=[])
    with patch.object(auto,"_caption_artifacts",return_value=artifacts), patch.object(auto,"_save_job",return_value=True), patch.object(auto,"_get_item",return_value={"url":"https://example.org","message_id":70}), patch.object(auto,"_caption_quality_buttons",return_value={"inline_keyboard":[[{"text":"480p"}]]}), patch.object(auto,"_panel"), patch.object(auto,"_deliver_post") as send:
        assert auto._run_delivery(Mock(), job)
        calls = [c.args for c in send.call_args_list if c.args[2] == -3]
        assert len(calls) == 1 and calls[0][5] == 2
        assert calls[0][4]["from_chat_id"] == -2 and calls[0][4]["message_id"] == 70
        assert calls[0][4]["reply_markup"]["inline_keyboard"][0][0]["text"] == "My Label"


def test_directory_multimessage_import():
    from features import anime
    ui = Mock()
    ui.send.return_value = {"ok": True, "result": {"message_id": 22}}
    state = {"mid": 4, "index": 0, "action": "add"}
    db = Mock()
    def verify(tg, cid, bot):
        return True, "", {"title": f"Sky {-cid-1002100000000} Hindi"}, 55
    with patch.object(chats, "store", db), patch.object(chats, "page"), patch.object(anime, "_validate_target", verify), patch.object(chats.picker, "can_manage", return_value=True):
        for batch in range(4):
            text = "\n".join(f"{i+1}. Sky {i} / -100{2100000000+i} / https://t.me/DemoBot?start=Sample{i}" for i in range(batch*40,batch*40+40))
            chats.receive(ui, 7, state, {"text": text, "message_id": 40+batch})
        db.update_one.assert_not_called()
        ui._delete_private_transient_ids.assert_not_called()
        chats.receive(ui, 7, state, {"text":chats.CHECK, "message_id": 50})
        assert db.update_one.call_count == 160
        ui._delete_private_transient_ids.assert_called_once_with(7, [50, 22, 40, 41, 42, 43])
        assert sum(c.args[1] == "<i>Checking...</i>" for c in ui.send.call_args_list) == 1


def test_allpromo_displayed_added_chats_selects_only_saved_rows():
    from features import allpromo
    state = {"step": "chats"}
    msg = {"from": {"id": 42}, "chat": {"id": 42, "type": "private"}, "text": "ᴀᴅᴅᴇᴅ ᴄʜᴀᴛꜱ"}
    with patch.dict(allpromo._STATES, {42: state}), patch.object(chats, "records", return_value=[{"_id": -123, "name": "demo"}]), patch.object(allpromo, "_targets") as panel:
        assert allpromo.handle_message(msg, Mock(), lambda uid: True, [42])
        panel.assert_called_once()
        assert state["destinations"] == [-123]
        assert state["step"] == "chats"


def test_styled_title_and_ambiguous_seasons():
    post = "• Tɪᴛʟᴇ: Night, Sky Hindi\n➥ Sᴇᴀꜱᴏɴ: 02\nEpisode: {count}"
    title, season = chats.identity(post)
    assert chats.key(title) == "night sky" and season == 2
    with patch.object(chats, "lookup") as lookup:
        assert chats.saved_details(None, 42, post + "\nSeason: 3") is None
        lookup.assert_not_called()


def test_details_preview_suppressed_on_edit():
    import bot
    row = {"name": "night sky", "link": "https://t.me/DemoBot?start=Example"}
    with patch.object(chats, "store") as db, patch.object(bot, "tg", return_value={"ok": True}) as tg, patch.object(bot, "_clear_session"):
        db.find_one.return_value = row
        chats.page(bot, 42, 21, 0, -100777)
        payload = next(c.args[1] for c in tg.call_args_list if c.args[0] == "editMessageText")
        assert payload["link_preview_options"] == {"is_disabled": True}
        assert row["link"] in payload["text"]


def test_season_forward_source_and_manual_fallback():
    state = {"mid": 21, "index": 0, "cid": -100777, "action": "season"}
    ui = Mock()
    origin = {"type": "channel", "chat": {"id": -100555}, "message_id": 321}
    with patch.object(chats, "store") as db, patch.object(chats, "page"):
        db.find_one.return_value = {"key": "night sky"}
        for caption in ("Other Name\nSeason 2", "Night Sky\nSeason 2\nSeason 3", "Night Sky"):
            chats.receive(ui, 42, state, {"caption": caption, "forward_origin": origin})
        chats.receive(ui, 42, state, {"caption": "Night Sky\nSeason 2", "forward_origin": {"type": "hidden_user"}})
        db.update_one.assert_not_called()
        chats.receive(ui, 42, state, {"caption": "Night Sky Hindi\nSᴇᴀꜱᴏɴ: 02\nEpisodes: 12", "forward_origin": origin, "message_id": 999})
        ui._delete_private_transient_ids.assert_called_once_with(42, [999])
        selector, update = db.update_one.call_args.args
        ref = update["$set"]["seasons.2"]
        assert selector == {"_id": -100777} and ref["chat"] == -100555 and ref["message"] == 321
        chats.receive(ui, 42, state, {"text": "3 https://t.me/c/777/343"})
        assert db.update_one.call_args.args[1]["$set"]["seasons.3"]["message"] == 343


def test_directory_partial_and_failed_cleanup():
    from features import anime
    ui = Mock()
    state = {"mid": 4, "index": 0, "action": "add"}
    with patch.object(chats, "store") as db, patch.object(chats, "page"), patch.object(anime, "_validate_target", return_value=(True, "", {"title": "Night Sky"}, 55)), patch.object(chats.picker, "can_manage", return_value=True):
        chats.receive(ui, 7, state, {"text": "Night Sky", "message_id": 10})
        ui._delete_private_transient_ids.assert_not_called()
        message = {"text": "-1002100000001 / https://t.me/DemoBot?start=Key", "message_id": 11}
        db.update_one.side_effect = RuntimeError("offline")
        with pytest.raises(RuntimeError):
            chats.receive(ui, 7, state, message)
        ui._delete_private_transient_ids.assert_not_called()
        db.update_one.side_effect = None
        chats.receive(ui, 7, state, message)
        ui._delete_private_transient_ids.assert_called_once_with(7, [11, 10])


def test_keep_list_message_with_invalid_row():
    from features import anime
    ui = Mock()
    ui.send.return_value = {"result": {"message_id": 22}}
    state = {"mid": 4, "index": 0, "action": "add"}
    with patch.object(chats, "store"), patch.object(chats, "page"), patch.object(anime, "_validate_target", return_value=(True, "", {"title": "Night Sky"}, 55)), patch.object(chats.picker, "can_manage", return_value=True):
        line = "Night Sky / -1002100000001 / https://t.me/DemoBot?start=Key"
        chats.receive(ui, 7, state, {"message_id": 31, "text": line + "\nInvalid"})
        chats.receive(ui, 7, state, {"message_id": 32, "text": line})
        chats.receive(ui, 7, state, {"message_id": 33, "text": chats.CHECK})
        ui._delete_private_transient_ids.assert_called_once_with(7, [33, 22, 32])
