from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from wzgram.enums import ChatMemberStatus
from wzgram.errors import ChatAdminRequired, UserNotParticipant

from core import owner_settings
from core.force_subscription import ForceSubChannel, ForceSubscription, parse_chat_reference
from TechVJ import force_sub_handler as handler, save

OWNER = handler.OWNER_ID
USER = OWNER + 5
PUBLIC = ForceSubChannel(-1001111111111, 'Asosiy', 'https://t.me/asosiy')
PRIVATE = ForceSubChannel(-1002222222222, 'Yopiq', 'https://t.me/+abc')


@pytest.fixture
def settings(tmp_path, monkeypatch):
    instance = ForceSubscription(tmp_path / 'force_sub.json')
    monkeypatch.setattr(handler, 'force_subscription', instance)
    return instance


def bot(members=None, error=None, **extra):
    """Fake bot: `members` maps chat id to a status, a missing id means not joined."""
    members = members or {}

    async def get_chat_member(chat_id, user_id):
        if error is not None:
            raise error
        if chat_id not in members:
            raise UserNotParticipant()
        return SimpleNamespace(status=members[chat_id], is_member=True)

    return SimpleNamespace(get_chat_member=AsyncMock(side_effect=get_chat_member),
                           send_message=AsyncMock(), **extra)


def message(user_id=USER, text='https://t.me/c/1/2'):
    return SimpleNamespace(text=text, id=7, chat=SimpleNamespace(id=user_id),
                           from_user=SimpleNamespace(id=user_id), reply=AsyncMock())


def test_nothing_is_checked_until_a_channel_is_added_and_enabled(settings):
    client = bot()
    assert asyncio.run(handler.check_force_sub(client, message())) is True
    settings.add(PUBLIC)
    settings.set_enabled(False)
    assert asyncio.run(handler.check_force_sub(client, message())) is True
    client.get_chat_member.assert_not_awaited()


def test_member_passes_and_is_not_rechecked_on_every_message(settings):
    settings.add(PUBLIC)
    settings.add(PRIVATE)
    client = bot({PUBLIC.chat_id: ChatMemberStatus.MEMBER, PRIVATE.chat_id: ChatMemberStatus.ADMINISTRATOR})
    msg = message()
    assert asyncio.run(handler.check_force_sub(client, msg)) is True
    assert asyncio.run(handler.check_force_sub(client, msg)) is True
    assert client.get_chat_member.await_count == 2
    msg.reply.assert_not_awaited()


@pytest.mark.parametrize('status', [ChatMemberStatus.LEFT, ChatMemberStatus.BANNED])
def test_left_or_banned_user_is_not_a_member(settings, status):
    settings.add(PUBLIC)
    assert asyncio.run(settings.missing(bot({PUBLIC.chat_id: status}), USER)) == [PUBLIC]


def test_non_member_gets_join_buttons_only_for_missing_channels(settings):
    settings.add(PUBLIC)
    settings.add(PRIVATE)
    msg = message()
    client = bot({PUBLIC.chat_id: ChatMemberStatus.MEMBER})
    assert asyncio.run(handler.check_force_sub(client, msg)) is False
    rows = msg.reply.await_args.kwargs['reply_markup'].inline_keyboard
    assert [(row[0].text, row[0].url) for row in rows[:-1]] == [('➕ Yopiq', 'https://t.me/+abc')]
    assert rows[-1][0].callback_data == handler.CHECK_CALLBACK


def test_owner_is_never_asked_to_subscribe(settings):
    settings.add(PUBLIC)
    client = bot()
    assert asyncio.run(handler.check_force_sub(client, message(OWNER))) is True
    client.get_chat_member.assert_not_awaited()


def test_unreadable_channel_does_not_lock_users_out_and_owner_is_told_once(settings):
    settings.add(PUBLIC)
    client = bot(error=ChatAdminRequired())
    for _ in range(3):
        settings._confirmed.clear()
        assert asyncio.run(handler.check_force_sub(client, message())) is True
    assert client.send_message.await_count == 1
    assert client.send_message.await_args.args[0] == OWNER
    assert PUBLIC.chat_id in settings.problems


def test_check_button_rechecks_and_confirms_after_joining(settings):
    settings.add(PUBLIC)
    query = SimpleNamespace(from_user=SimpleNamespace(id=USER), answer=AsyncMock(),
                            message=SimpleNamespace(edit_text=AsyncMock(), edit_reply_markup=AsyncMock()))
    asyncio.run(handler.force_sub_callback_handler(bot(), query))
    assert query.answer.await_args.kwargs == {'show_alert': True}
    query.message.edit_text.assert_not_awaited()

    asyncio.run(handler.force_sub_callback_handler(bot({PUBLIC.chat_id: ChatMemberStatus.MEMBER}), query))
    query.message.edit_text.assert_awaited_once()


def command(client, text, user_id=OWNER):
    msg = message(user_id, text)
    asyncio.run(handler.cmd_forcesub(client, msg))
    return msg.reply.await_args.args[0] if msg.reply.await_args else None


def admin_bot(chat, status=ChatMemberStatus.ADMINISTRATOR, **extra):
    return SimpleNamespace(me=SimpleNamespace(id=99), get_chat=AsyncMock(return_value=chat),
                           get_chat_member=AsyncMock(return_value=SimpleNamespace(status=status)), **extra)


def test_owner_adds_public_channel_by_username(settings):
    chat = SimpleNamespace(id=PUBLIC.chat_id, title='Asosiy', username='asosiy', invite_link=None)
    client = admin_bot(chat)
    assert 'qo\'shildi' in command(client, '/forcesub add @asosiy')
    client.get_chat.assert_awaited_once_with('@asosiy')
    assert settings.channels == [PUBLIC]
    assert json.loads(settings.path.read_text())['channels'][0]['chat_id'] == PUBLIC.chat_id


def test_channel_is_rejected_when_bot_is_not_admin(settings):
    chat = SimpleNamespace(id=PUBLIC.chat_id, title='Asosiy', username='asosiy', invite_link=None)
    assert 'admin emas' in command(admin_bot(chat, ChatMemberStatus.MEMBER), '/forcesub add @asosiy')
    assert settings.channels == []


def test_private_channel_uses_given_link_or_a_created_one_and_never_lacks_a_button(settings):
    chat = SimpleNamespace(id=PRIVATE.chat_id, title='Yopiq', username=None, invite_link=None)
    command(admin_bot(chat), f'/forcesub add {PRIVATE.chat_id} https://t.me/+abc Mening kanalim')
    assert settings.channels == [ForceSubChannel(PRIVATE.chat_id, 'Mening kanalim', 'https://t.me/+abc')]

    created = AsyncMock(return_value=SimpleNamespace(invite_link='https://t.me/+new'))
    command(admin_bot(chat, create_chat_invite_link=created), '/forcesub add 2222222222')
    assert settings.channels == [ForceSubChannel(PRIVATE.chat_id, 'Yopiq', 'https://t.me/+new')]

    settings.remove(PRIVATE.chat_id)
    failing = AsyncMock(side_effect=ChatAdminRequired())
    assert 'https://t.me/+' in command(admin_bot(chat, create_chat_invite_link=failing),
                                       f'/forcesub add {PRIVATE.chat_id}')
    assert settings.channels == []


def test_owner_removes_toggles_and_lists_channels(settings):
    settings.add(PUBLIC)
    settings.add(PRIVATE)
    assert 'Asosiy' in command(None, '/forcesub') and 'Yopiq' in command(None, '/forcesub')
    command(None, '/forcesub remove 1')
    command(None, '/forcesub remove @nomalum')
    assert settings.channels == [PRIVATE]
    command(None, f'/forcesub remove {PRIVATE.chat_id}')
    assert settings.channels == []
    command(None, '/forcesub off')
    assert settings.enabled is False
    command(None, '/forcesub on')
    assert settings.enabled is True


def test_command_is_owner_only(settings):
    assert command(None, '/forcesub off', USER) is None
    assert settings.enabled is True


def test_settings_survive_restart_and_a_damaged_file_disables_the_check(settings):
    settings.add(PUBLIC)
    restored = ForceSubscription(settings.path)
    restored.load()
    assert restored.channels == [PUBLIC] and restored.active
    settings.path.write_text('{"enabled": true, "channels": [{"chat_id": "x"}]}')
    restored.load()
    assert restored.active is False
    assert owner_settings.FILES['force_sub'].name == 'force_sub.json'


@pytest.mark.parametrize('raw, expected', [
    ('@kanal', '@kanal'), ('kanal', '@kanal'), ('https://t.me/kanal', '@kanal'),
    ('-1001234567890', -1001234567890), ('1234567890', -1001234567890),
    ('https://t.me/+abc', None), ('https://t.me/c/1/2', None),
])
def test_channel_reference_parsing(raw, expected):
    assert parse_chat_reference(raw) == expected


def test_owner_help_mentions_the_command_and_still_fits_one_message():
    from TechVJ import owner_commands
    msg = message(OWNER, '/ownerhelp')
    asyncio.run(owner_commands.cmd_ownerhelp(None, msg))
    text = msg.reply.await_args.args[0]
    assert '/forcesub' in text
    assert len(text.encode('utf-16-le')) // 2 <= 4096


def test_link_from_a_non_member_is_not_processed(monkeypatch):
    monkeypatch.setattr(save, 'check_force_sub', AsyncMock(return_value=False))
    restricted = AsyncMock(return_value=(True, ''))
    monkeypatch.setattr(save, '_validate_restricted_channel_request', restricted)
    asyncio.run(save._save_request(None, message(), 'https://t.me/c/1234567890/5'))
    save.check_force_sub.assert_awaited_once()
    restricted.assert_not_awaited()
