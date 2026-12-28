"""Telegram DM chrome only. Never apply these transforms to post content."""
import html
import re

SMALL = str.maketrans("ᴀʙᴄᴅᴇғɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡˣʏᴢ", "abcdefghijklmnopqrstuvwxyz")
CAPS = str.maketrans({letter: chr(glyph) for glyph, letter in SMALL.items()})


CAPS.update({ord(chr(k).upper()): v for k, v in CAPS.items()})


def small_caps(value):
    return str(value or "").translate(CAPS)


TAG = re.compile(r"(</?(?:a|b|strong|i|em|u|ins|s|strike|del|span|code|pre|tg-emoji|tg-spoiler|blockquote)\b[^>]*>)", re.I)
ENTITY = re.compile(r"(&(?:lt|gt|amp|quot|#\d+|#x[\da-f]+);)", re.I)
SUCCESS = re.compile(
    r"^(?:success(?:ful(?:ly)?)?|done|completed|saved|published|updated|added|removed|deleted|replaced)\b"
    r"|^.{0,55}\b(?:successfully|saved|published|updated|completed|added|removed|deleted|copied|sent|promoted|replaced|finished|verified|configured|applied|restored|granted|enabled|disabled|cleared|cancelled)(?:[.!✔✨\s]|$)", re.I)
NEGATIVE = re.compile(r"\b(?:failed|failure|cannot|error|unable|not|couldn['’]t|nothing|never|no|please|will|should|can|must|if|missing|unsuccessful)\b|❌|⚠", re.I)


def button_label(label, small_caps=small_caps):
    raw = str(label or "").strip()
    if raw.startswith("@"):
        return raw
    clean = re.sub(r"^(?:[✚➕+❮‹«←⬅🔙\ufe0f]\s*)+", "", raw)
    key = clean.translate(SMALL).lower()
    if re.match(r"^add\b", key):
        return "✚ " + small_caps(clean)
    if re.match(r"^(?:go\s+)?back\b", key):
        return "❮❮ " + small_caps(clean)
    return small_caps(clean if clean and raw.startswith(("✚", "➕", "+ ")) else raw)


def is_back(button):
    if isinstance(button, dict) and any(button.get(key) for key in ("_preserve_button_content", "_user_button_text", "url", "copy_text")):
        return False
    return isinstance(button, dict) and bool(re.match(
        r"^(?:go\s+)?back\b", re.sub(r"^[^a-z0-9]+", "", str(button.get("text", "")).translate(SMALL).lower())))


def _escaped(value):
    return "".join(part if i % 2 else html.escape(part, quote=False)
                   for i, part in enumerate(ENTITY.split(value)))


def _italic(value):
    """Keep existing markup and stylized words intact, including multiline code."""
    chunks = []
    literal = 0
    for i, token in enumerate(TAG.split(value)):
        if i % 2:
            if re.match(r"</?(?:i|em|code|pre|tg-emoji)\b", token, re.I):
                literal += -1 if token.startswith("</") else 1
            chunks.append(token)
        else:
            span = _escaped(token)
            if not literal and span.strip():
                span = re.sub(r"^(\s*)(.*?)(\s*)$", r"\1<i>\2</i>\3", span, flags=re.S)
            chunks.append(span)
    return "".join(chunks)


def panel_heading(value):
    """Style only visible heading letters, preserving links, entities and IDs."""
    first = True

    def convert(match):
        nonlocal first
        if match[1]:
            return match[1]
        word = match[2].translate(SMALL).lower()
        if first:
            first = False
            return word[0].upper() + word[1:].translate(CAPS)
        return word.translate(CAPS)

    return re.sub(r"(<a\b[^>]*>.*?</a>|<code>.*?</code>|<[^>]+>|&(?:\w+|#\d+);|@\w+|https?://\S+)"
                  r"|([a-zᴀʙᴄᴅᴇғɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡˣʏᴢ]+)", convert, value, flags=re.I)


def panel(value, title=None, *, rows=None):
    value = str(value or "").strip()
    first, _, rest = value.partition("\n")
    if title and not re.search(r"<(?:b|strong|u|ins)>", first, re.I) and (
            not rest or len(first) > 72 or first.startswith("<i>")):
        first, rest = title, value
    first = re.sub(r"</?(?:b|strong|u|ins|i|em)>", "", first, flags=re.I).strip()
    heading = panel_heading(first)
    heading = "".join(part if i % 2 else _escaped(part)
                      for i, part in enumerate(TAG.split(heading)))
    rest = re.sub(r"(?m)^\s*━{4,}\s*$", "", rest).strip()
    rest = re.sub(r"(?m)^([ \t]*(?:<(?:i|b|u|strong|em)>[ \t]*)*)✨[ \t]*", r"\1", rest)
    return f"<b><u>{heading}</u></b>" + ("\n\n" + _italic(rest) if rest else "")


def prompt(value, *, success=None, html_mode=True):
    value = str(value or "")
    if html_mode:
        value = re.sub(r"^((?:<b><u>|<u><b>))(.+?)(</u></b>|</b></u>)",
                       lambda m: m[1] + panel_heading(m[2]) + m[3], value)
    plain = TAG.sub("", value).strip().split("\n", 1)[0].translate(SMALL)
    if success is None:
        success = (plain.startswith(("✅", "✔")) or SUCCESS.search(plain)) and not NEGATIVE.search(plain)
    if success and "✨" not in plain:
        value = "✨ " + re.sub(r"^\s*[✅✔]\ufe0f?\s*", "", value)
    rendered = _italic(value if html_mode else html.escape(value, quote=False))
    return re.sub(r"^<i>✨</i>\s*<i>", "<i>✨ ", rendered)


def with_back(rows, parent=None, direct=False):
    clean = []
    found = False
    for row in rows:
        items = []
        for item in row:
            if is_back(item):
                if direct or found:
                    continue
                found = True
            items.append(item)
        if items:
            clean.append(items)
    if parent and not direct and not found and not any(is_cancel(b) for row in clean for b in row):
        clean.append([{"text": "❮❮ ʙᴀᴄᴋ", "callback_data": parent}])
    back = any(is_back(b) for row in clean for b in row)
    result = []
    for row in clean:
        items = []
        for button in row:
            if is_cancel(button):
                if back:
                    continue
                button = dict(button, style="danger")
            elif is_back(button):
                button = dict(button, style="primary")
            items.append(button)
        if items:
            result.append(items)
    return result


def is_notice(value):
    plain = TAG.sub("", str(value)).strip().translate(SMALL).lower()
    return bool(re.match(r"^(?:❌|⚠|failed|invalid|could not|error|save failed|nothing to |no buttons|the (?:template|post) could not)", plain)
                or "could not be saved" in plain or "final save failed" in plain)


def is_cancel(button):
    if isinstance(button, dict) and (not button.get("callback_data") or any(
            button.get(k) for k in ("_preserve_button_content", "_user_button_text", "url", "copy_text"))):
        return False
    label = button.get("text", "") if isinstance(button, dict) else str(button)
    return bool(re.match(r"^[^a-z]*cancel\b", label.translate(SMALL).lower()))


def _entity_tags(entity):
    kind = entity["type"]
    tag = {"bold": "b", "italic": "i", "underline": "u", "strikethrough": "s",
           "spoiler": "tg-spoiler", "code": "code", "blockquote": "blockquote"}.get(kind)
    if tag:
        return f"<{tag}>", f"</{tag}>"
    if kind == "expandable_blockquote":
        return "<blockquote expandable>", "</blockquote>"
    if kind == "pre":
        language = html.escape(str(entity.get("language") or ""))
        if language:
            return f'<pre><code class="language-{language}">', "</code></pre>"
        return "<pre>", "</pre>"
    if kind == "custom_emoji":
        emoji_id = str(entity.get("custom_emoji_id") or "")
        if emoji_id.isdecimal():
            return f'<tg-emoji emoji-id="{emoji_id}">', "</tg-emoji>"
    if kind in ("text_link", "text_mention"):
        url = entity.get("url")
        if kind == "text_mention":
            user = entity.get("user") or {}
            uid = user.get("id") if isinstance(user, dict) else getattr(user, "id", None)
            url = f"tg://user?id={uid}" if uid else None
        if url:
            return f'<a href="{html.escape(str(url))}">', "</a>"
    return None


def entity_html(text, entities):
    """Escape once and reopen crossing spans at valid UTF-16 boundaries."""
    if not entities:
        return html.escape(text, quote=False)
    offsets = {0: 0}
    units = 0
    for index, char in enumerate(text, 1):
        units += 1 + (ord(char) > 0xffff)
        offsets[units] = index
    starts, ends = {}, {}
    for index, entity in enumerate(entities):
        start = int(entity["offset"])
        end = start + int(entity["length"])
        tags = _entity_tags(entity)
        if not tags or start not in offsets or end not in offsets or end <= start:
            continue
        starts.setdefault(start, []).append((-end, index, tags))
        ends.setdefault(end, set()).add(index)
    active, out, cursor = [], [], 0
    for point in sorted(starts.keys() | ends.keys()):
        pos = offsets[point]
        out.append(html.escape(text[cursor:pos], quote=False))
        cursor = pos
        if point in ends:
            closing = ends[point]
            first = next(i for i, span in enumerate(active) if span[1] in closing)
            tail = active[first:]
            out.extend(span[2][1] for span in reversed(tail))
            active[first:] = [span for span in tail if span[1] not in closing]
            out.extend(span[2][0] for span in active[first:])
        for span in sorted(starts.get(point, ())):
            active.append(span)
            out.append(span[2][0])
    return "".join(out) + html.escape(text[cursor:], quote=False)
