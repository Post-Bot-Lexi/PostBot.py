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
    with patch.object(auto,"_caption_artifacts",return_value=artifacts), patch.object(auto,"_save_job",return_value=True), patch.object(auto,"_get_item",return_value={"url":"https://example.org","message_id":70}), patch.object(auto,"_caption_fake_buttons",return_value={"inline_keyboard":[[{"text":"480p"}]]}), patch.object(auto,"_panel"), patch.object(auto,"_deliver_post") as send:
        assert auto._run_delivery(Mock(), job)
        calls = [c.args for c in send.call_args_list if c.args[2] == -3]
        assert len(calls) == 1 and calls[0][5] == 2
        assert calls[0][4]["from_chat_id"] == -2 and calls[0][4]["message_id"] == 70
        assert calls[0][4]["reply_markup"]["inline_keyboard"][0][0]["text"] == "My Label"
