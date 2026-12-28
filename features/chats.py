"""Owner-managed delivery directory. Never infer a recipient from a partial title."""
import calendar
import html
import re
import unicodedata
from datetime import datetime, timezone

from . import destination_picker as picker

store = None
CAPS = str.maketrans("ᴀʙᴄᴅᴇғɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡˣʏᴢ", "abcdefghijklmnopqrstuvwxyz")
LINK = re.compile(r'https://t\.me/[a-z][a-z0-9_]{2,28}bot\?start=[a-z0-9_-]{1,64}(?![a-z0-9_-])', re.I)
NUMBER = re.compile(r'(?<!\w)-?\d{6,16}(?!\w)')
CHECK = "ᴄʜᴇᴄᴋ ᴄʜᴀᴛꜱ"
BULK = "Send a chat name, ID and Link Bot URL. For a list, send one chat per line across one or more messages, then tap Check Chats."


def clean(value):
    words = re.findall(r'[^\W_]+', unicodedata.normalize("NFKC", value).lower().translate(CAPS))
    return " ".join(w for w in words if w != "hindi")


def key(value):
    return " ".join(sorted(clean(value).split()))


def lookup(title):
    if store is None or not key(title):
        return None
    rows = list(store.find({"key": key(title)}).limit(2))
    return rows[0] if len(rows) == 1 else None


def records():
    return list(store.find({"key": {"$exists": True}}, {"name": 1}).sort("_id", 1)) if store is not None else []


def parse(line):
    line = re.sub(r'^\s*[*•-]*\s*\d+[.)]\s*', '', line.replace("&#x20;", " "))
    links = set(LINK.findall(line))
    line = LINK.sub(" ", line)
    ids = NUMBER.findall(line)
    if len(links) > 1 or len(ids) > 1 or '://' in line:
        raise ValueError("Send one chat and one valid Link Bot URL per line.")
    return clean(NUMBER.sub(" ", line)), picker.chat_reference(ids[0]) if ids else None, next(iter(links), "")


def save_season(cid, season, origin, mid):
    now = datetime.now(timezone.utc)
    year, month = divmod(now.year * 12 + now.month + 5, 12)
    expiry = now.replace(year=year, month=month+1, day=min(now.day, calendar.monthrange(year, month+1)[1]))
    result = store.update_one({"_id": cid}, {"$set": {f"seasons.{int(season)}": {
        "chat": origin, "message": mid, "expires": expiry.timestamp()}}})
    return result.matched_count != 0


def page(ui, uid, mid, index=0, cid=None):
    from .owner_settings import _panel
    ui._clear_session(uid)
    if cid:
        row = store.find_one({"_id": cid})
        if row:
            body = f"{row['name']} · {cid}\n{row['link']}\nReview this chat or update its saved season message."
            for number, item in row.get("seasons", {}).items():
                if item["expires"] > datetime.now(timezone.utc).timestamp():
                    body += f"\nSeason {number} · Message {item['message']}"
            return _panel(ui, uid, mid, "Chat details", body, [
                [ui.btn("Edit chat", f"cfg:edit:chats:{index}:{cid}")],
                [ui.btn("Update season", f"cfg:season:chats:{index}:{cid}")],
                [ui.btn("Back", f"cfg:open:chats:{index}")]])
    items = records()
    rows = [[ui.btn(r["name"], f"cfg:view:chats:{index}:{r['_id']}")] for r in items[index:index+8]]
    nav = []
    if index:
        nav.append(ui.btn("Previous", f"cfg:open:chats:{index-8}"))
    if len(items) > index+8:
        nav.append(ui.btn("Next", f"cfg:open:chats:{index+8}"))
    if nav:
        rows.append(nav)
    rows += [[ui.btn("✚ Add chat", f"cfg:add:chats:{index}")], [ui.btn("Back", "settings")]]
    return _panel(ui, uid, mid, "Chats", f"Manage delivery chats, Link Bot URLs and saved season messages.\nSaved chats: {len(items)}", rows)


def callback(ui, uid, mid, action, args):
    index = max(0, int(args[0])) if args else 0
    cid = int(args[1]) if len(args) > 1 else None
    if action in ("open", "view"):
        return page(ui, uid, mid, index, cid)
    state = dict(flow="installation", field="directory", mid=mid, index=index, cid=cid, action=action)
    if action == "season":
        from .owner_settings import _panel
        _panel(ui, uid, mid, "Update season", "Forward the original season details post, or send the season number and a Telegram post link.",
               [[ui.btn("Back", f"cfg:view:chats:{index}:{cid}")]])
    else:
        state["picker"] = True
        bulk = action in ("add", "bulk")
        ui.picker_prompt(uid, mid, BULK if bulk else "Send the chat name, chat ID and Link Bot URL in any order. Use one line per chat.")
        controls = (CHECK, picker.BACK) if bulk else (picker.BACK,)
        picker.open_keyboard(ui.tg, uid, picker.keyboard(state, confirm=False, controls=controls))
    ui._set_session(uid, state)


def receive(ui, uid, state, msg):
    mid, index, cid = state["mid"], state["index"], state.get("cid")
    text = (msg.get("text") or "").strip()
    current = msg.get("message_id")
    def cleanup(ids):
        ui._delete_private_transient_ids(uid, list(dict.fromkeys(i for i in ids if i and i != mid)))

    if text == picker.BACK:
        cleanup([current])
        ui._dismiss_native_reply_keyboard(uid)
        return page(ui, uid, mid, index, cid)
    if state["action"] == "season":
        origin = msg.get("forward_origin") or {}
        if origin or msg.get("forward_from_chat") or msg.get("forward_date"):
            source = (origin.get("chat") or origin.get("sender_chat") or msg.get("forward_from_chat") or {}).get("id")
            post = origin.get("message_id") or msg.get("forward_from_message_id")
            title, number = identity(msg.get("caption") or text)
            if source and source < 0 and source != cid and post and number:
                row = store.find_one({"_id": cid})
                if not row or key(title) != row["key"]:
                    return ui.send(uid, "<i>The forwarded title does not match the selected chat. Check the post and try again.</i>")
        else:
            match = re.fullmatch(r'(\d{1,4})\s+https://t.me/c/(\d+)/(\d+)', text)
            source, number, post = cid, None, None
            if match and int("-100"+match[2]) == cid:
                number, post = int(match[1]), int(match[3])
        if not source or source >= 0 or not number or not post or post < 1:
            return ui.send(uid, "<i>Forward a post with one season number and a visible source, or send the season number and a post link from this chat.</i>")
        if not save_season(cid, number, source, post):
            return ui.send(uid, "<i>Chat unavailable. Open Chats and select it again.</i>")
        cleanup([current])
    else:
        from . import anime
        lines = [s for s in text.splitlines() if s.strip()] or [""]
        shared_input = msg.get("chat_shared") or msg.get("forward_origin") or msg.get("forward_from_chat")
        parts = state.get("parts", [])
        batch = bool(parts or state["action"] == "bulk" or (
            not cid and not shared_input and (len(lines) > 1 or text == CHECK)))
        if batch:
            if state.get("inputs"):
                return ui.send(uid, "<i>Finish the current chat or go back before sending a list.</i>")
            if shared_input or not text:
                return ui.send(uid, "<i>Send one line per chat, including the chat ID and Link Bot URL.</i>")
            if text != CHECK:
                parts.extend(lines)
                state["parts"] = parts
                state.setdefault("sources", []).extend([current] * len(lines))
                ui._set_session(uid, state)
                return ui.picker_prompt(uid, mid, f"{BULK}\nRows received: {len(parts)}")
            if not parts:
                return ui.send(uid, "<i>Send the chat list first.</i>")
            lines = parts
        if msg.get("forward_origin") or msg.get("forward_from_chat") or msg.get("chat_shared") or (
                not batch and len(lines) == 1 and isinstance(picker.chat_reference(text), str) and not LINK.search(text)):
            try:
                shared = picker.selection(ui.tg, uid, state, msg)
            except ValueError:
                return ui.send(uid, "<i>Check the chat ID and administrator permissions.</i>")
            if not picker.selected_kind(state, shared.get("request_id")):
                return ui.send(uid, "<i>Use the current chat picker.</i>")
            lines = [str(shared["chat_id"])]
        if cid and len(lines) != 1:
            return ui.send(uid, "<i>Edit one chat at a time.</i>")
        check = ui.send(uid, "<i>Checking...</i>") if batch else {}
        failed, bot = [], None
        for i, line in enumerate(lines, 1):
            try:
                name, target, link = parse(line)
                old = store.find_one({"_id": cid}) if cid else {}
                if cid and (not old or target and target != cid):
                    raise ValueError("Use the saved chat ID.")
                target = target or cid or state.get("target")
                name = name or state.get("name", "")
                link = link or state.get("link") or old.get("link")
                if target:
                    ok, reason, info, bot = anime._validate_target(ui.tg, target, bot)
                    if not ok or not picker.can_manage(ui.tg, uid, target):
                        raise ValueError("Check the chat ID and administrator permissions.")
                    actual = clean(info.get("title") or "")
                    if actual and name and key(name) != key(actual):
                        raise ValueError("The chat name does not match Telegram.")
                    name = actual or name
                missing = [k for k, v in (("chat ID", target), ("chat name", name or not target), ("Link Bot URL", link)) if not v]
                if missing:
                    if not batch:
                        state.setdefault("inputs", []).append(current)
                        state.update(target=target, name=name, link=link)
                        ui._set_session(uid, state)
                    raise ValueError("Send the " + " and ".join(missing) + ".")
                store.update_one({"_id": target}, {"$set": {"name": name, "key": key(name), "link": link}}, upsert=True)
            except ValueError as exc:
                if not batch:
                    return ui.send(uid, "<i>" + html.escape(str(exc)) + "</i>")
                failed.append(str(i))
        sources = state.get("sources", [])
        keep = {sources[int(i)-1] for i in failed if int(i) <= len(sources)}
        cleanup([current, ((check or {}).get("result") or {}).get("message_id"), *state.get("inputs", []),
                 *(i for i in sources if i not in keep)])
        ui._dismiss_native_reply_keyboard(uid)
        if failed:
            page(ui, uid, mid, index, cid)
            return ui.send(uid, f"<i>Saved {len(lines)-len(failed)} chats. Check rows {', '.join(failed)}.</i>")
    page(ui, uid, mid, index, cid)
    ui.send(uid, "<i>✨ Chat details saved.</i>")


def identity(text):
    """Require a real title and an explicit season before reusing a poster."""
    from . import auto
    plain = auto._plain_font(re.sub(r"<[^>]+>", " ", text)).translate(CAPS)
    numbers = {int(n) for n in re.findall(
        r"(?i)\b(?:season\s*(?:(?:number|no\.?)\s*)?[:#=–—\-]?\s*|s)(\d{1,3})(?=\b|e\d)", plain)}
    season = next(iter(numbers)) if len(numbers) == 1 else None
    if not numbers:
        season = auto._season_number(plain)
    for line in plain.splitlines():
        line = re.sub(r"(?i)^\W*(?:anime(?:\s+name)?|title|name)\s*[:=–—-]\s*", "", line)
        if clean(line) and not re.search(r"(?i)\b(?:season|episodes?|ep|audio|quality)\b", line):
            return line, season
    return "", season


def saved_details(tg, uid, text):
    from . import change
    title, number = identity(text)
    row = lookup(title) if number else None
    ref = (row or {}).get("seasons", {}).get(str(number))
    if not ref or ref["expires"] <= datetime.now(timezone.utc).timestamp():
        return None
    post, error = change._inspect_change_source_message(tg, ref["chat"], ref["message"], uid)
    if error or not post:
        return None
    name, season = identity(post.get("caption") or post.get("text") or "")
    if season != number or key(name) != row["key"]:
        return None
    return dict(post, _directory_cached=True, forward_origin={"chat": {"id": ref["chat"]}, "message_id": ref["message"]})
