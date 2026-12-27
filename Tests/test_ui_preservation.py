from unittest.mock import Mock, call

import bot
from features import destination_picker
from ui import formatting


def test_owner_labels_are_not_navigation():
    row = [{"text": "Back to HOME", "url": "https://example.org"},
           {"text": "Add Code", "copy_text": {"text": "X"}, "style": "danger"},
           {"text": "Back", "callback_data": "edit_item", "_user_button_text": True}]
    rows = formatting.with_back([row], parent="parent")
    assert rows[1][0]["callback_data"] == "parent"
    assert formatting.with_back(rows, direct=True) == [row]
    result = bot.kb([row])["inline_keyboard"][0]
    assert [item["text"] for item in result] == [item["text"] for item in row]
    assert result[1]["style"] == "danger"


def test_rejected_picker_helper_is_replaced_then_deleted():
    tg = Mock(side_effect=[{"ok": False, "description": "MESSAGE_TEXT_EMPTY"},
                           {"ok": True, "result": {"message_id": 12}}, {}, {}])
    state = {"destination_keyboard_message_id": 10, "prompt_ids": [9, 10]}
    assert destination_picker.dismiss(tg, 7, state)
    assert tg.call_args_list[1:] == [
        call("sendMessage", {"chat_id": 7, "text": "...", "reply_markup": {"remove_keyboard": True}}),
        call("deleteMessage", {"chat_id": 7, "message_id": 12}),
        call("deleteMessage", {"chat_id": 7, "message_id": 10})]
    assert state == {"prompt_ids": [9]}
