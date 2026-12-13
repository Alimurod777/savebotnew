from __future__ import annotations

import ast
import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from wzgram import enums
from wzgram.enums import MessageMediaType

from TechVJ import post_command


def analyse(**fields):
    message = MagicMock()
    message.empty = False
    message.service = None
    message.has_protected_content = False
    message.media_group_id = None
    message.reply_markup = None
    message.text = message.caption = None
    message.entities = message.caption_entities = None
    for name, value in fields.items():
        setattr(message, name, value)
    client = SimpleNamespace(get_messages=AsyncMock(return_value=message))
    return asyncio.run(post_command.analyze_single_post(
        client, -1002468002070, 1871, chat_info={'title': 'Kurs', 'type': 'channel'}))


def test_post_with_link_preview_is_analysed_as_text():
    analysis = analyse(media=MessageMediaType.WEB_PAGE, text='Dars: https://example.com')
    assert analysis.error is None
    assert analysis.post_type == 'web_page'
    assert analysis.text == 'Dars: https://example.com'
    assert analysis.limit_type == 'message'


def test_photo_post_is_analysed():
    photo = SimpleNamespace(file_size=1024, width=640, height=480)
    analysis = analyse(media=MessageMediaType.PHOTO, caption='Izoh', photo=photo)
    assert analysis.error is None
    assert analysis.post_type == 'photo'
    assert analysis.text == 'Izoh'


def test_every_media_type_has_a_name():
    for media in MessageMediaType:
        assert isinstance(post_command.get_media_type_str(media), str)


def test_code_only_uses_enum_members_the_library_has():
    """A member renamed by the client library fails only when that line runs."""
    enum_names = {name for name in dir(enums) if isinstance(getattr(enums, name), type)}
    missing = []
    root = Path(post_command.__file__).resolve().parent.parent
    for folder in ('TechVJ', 'core', 'database'):
        for path in sorted((root / folder).rglob('*.py')):
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
                if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                        and node.value.id in enum_names and node.attr.isupper()
                        and not hasattr(getattr(enums, node.value.id), node.attr)):
                    missing.append(f'{path.name}:{node.lineno} {node.value.id}.{node.attr}')
    assert missing == []
