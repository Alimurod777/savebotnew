"""Keep `<placeholder>` text visible in messages sent with the default parse mode.

The default mode reads markdown and HTML together, and the HTML parser silently
drops any tag it does not know. Usage texts such as `/addchannel <channel_id>`
therefore reached the user without their arguments. Unknown tags are escaped
before parsing so they are shown as written; real formatting tags are untouched.
"""

import re

from pyrogram import enums
from pyrogram.parser.parser import Parser

# Tags the library's HTML parser turns into entities.
_FORMATTING_TAGS = frozenset({
    "b", "strong", "i", "em", "u", "ins", "s", "del", "strike", "blockquote",
    "pre", "code", "spoiler", "tg-spoiler", "span", "a", "emoji", "tg-emoji", "tg-time",
})
_TAG_RE = re.compile(r"<(/?)([A-Za-z][^<>\s/]*)([^<>]*)>")

_installed = False


def escape_unknown_tags(text: str) -> str:
    def replace(match):
        if match.group(2).lower() in _FORMATTING_TAGS:
            return match.group(0)
        return "&lt;" + match.group(0)[1:-1] + "&gt;"

    return _TAG_RE.sub(replace, text)


def install() -> None:
    global _installed
    if _installed:
        return

    original_parse = Parser.parse

    async def parse(self, text, mode=None):
        effective = mode
        if effective is None:
            effective = self.client.parse_mode if self.client else enums.ParseMode.DEFAULT
        if effective == enums.ParseMode.DEFAULT and text and "<" in str(text):
            text = escape_unknown_tags(str(text))
        return await original_parse(self, text, mode)

    Parser.parse = parse
    _installed = True
