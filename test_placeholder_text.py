from __future__ import annotations

import asyncio

import pytest
from wzgram import Client
from wzgram.enums import ParseMode

from core import placeholder_text

placeholder_text.install()


def parse(text, mode=None):
    client = Client("placeholder-test", api_id=1, api_hash="x", in_memory=True)
    return asyncio.run(client.parser.parse(text, mode))


@pytest.mark.parametrize("text, shown", [
    ("Usage: /ban <user_id>", "Usage: /ban <user_id>"),
    ("Usage: `/togglechannel <channel_id> <on|off>`", "Usage: /togglechannel <channel_id> <on|off>"),
    ("**Foydalanish:**\n`/addchannel <channel_id> <target_chat_id> [label]`",
     "Foydalanish:\n/addchannel <channel_id> <target_chat_id> [label]"),
    ("/sm <list|add|remove> <user_id>", "/sm <list|add|remove> <user_id>"),
])
def test_placeholders_survive_default_parse_mode(text, shown):
    assert parse(text)["message"] == shown


def test_real_formatting_is_still_parsed():
    result = parse('<b>Bold</b> **also** <a href="https://example.com">link</a> `x < 3`')
    assert result["message"] == "Bold also link x < 3"
    assert [type(entity).__name__ for entity in result["entities"]] == [
        "MessageEntityBold", "MessageEntityBold", "MessageEntityTextUrl", "MessageEntityCode"]


def test_entity_offsets_follow_the_kept_placeholder():
    result = parse("/ban <user_id> **now**")
    bold = result["entities"][0]
    assert result["message"][bold.offset:bold.offset + bold.length] == "now"


def test_other_parse_modes_are_untouched():
    assert parse("/ban <user_id>", ParseMode.DISABLED)["message"] == "/ban <user_id>"
    assert parse("<b>x</b> <user_id>", ParseMode.HTML)["message"] == "x"
