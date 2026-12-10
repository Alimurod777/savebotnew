from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from core import channel_monitor as channel_monitor_module
from core.channel_monitor import ChannelMonitor, MonitoredChannel
from core.restricted_channel_guard import validate_restricted_channel_id
from TechVJ import owner_commands, save

OWNER = owner_commands.OWNER_ID
CHANNEL = -1002520352750


@pytest.fixture
def monitor(tmp_path, monkeypatch):
    monkeypatch.setattr(channel_monitor_module, '_DATA_DIR', str(tmp_path))
    monkeypatch.setattr(channel_monitor_module, '_CHANNELS_FILE', str(tmp_path / 'channels.json'))
    instance = ChannelMonitor()
    monkeypatch.setattr(channel_monitor_module, 'channel_monitor', instance)
    monkeypatch.setattr(owner_commands, '_channel_monitor', instance)
    monkeypatch.setattr(owner_commands, '_CHANNEL_MONITOR_AVAILABLE', True)
    return instance


def run_command(handler, text):
    message = SimpleNamespace(text=text, chat=SimpleNamespace(id=OWNER),
                              from_user=SimpleNamespace(id=OWNER), reply=AsyncMock())
    asyncio.run(handler(None, message))
    return message.reply.await_args.args[0]


@pytest.mark.parametrize('text, target, label', [
    ('/addchannel -1002520352750', 0, ''),
    ('/addchannel 2520352750', 0, ''),
    ('/addchannel -1002520352750 Kurs kanali', 0, 'Kurs kanali'),
    ('/addchannel -1002520352750 123456789', 123456789, ''),
    ('/addchannel -1002520352750 7000000001 Kurs kanali', 7000000001, 'Kurs kanali'),
    ('/addchannel -1002520352750 -1001234567890 Kurs', -1001234567890, 'Kurs'),
])
def test_addchannel_needs_only_the_channel_id(monitor, text, target, label):
    reply = run_command(owner_commands.cmd_addchannel, text)
    entry = monitor.get_channel(CHANNEL)
    assert (entry.target_chat_id, entry.label, entry.enabled) == (target, label, True)
    assert 'himoyalandi' in reply


def test_addchannel_without_arguments_shows_usage(monitor):
    reply = run_command(owner_commands.cmd_addchannel, '/addchannel')
    assert '<channel_id> [target_chat_id] [label]' in reply
    assert monitor.get_all() == []


def test_protection_only_channel_blocks_users_until_toggled_off(monitor):
    run_command(owner_commands.cmd_addchannel, f'/addchannel {CHANNEL}')
    assert validate_restricted_channel_id(CHANNEL, user_id=OWNER + 1, owner_id=OWNER)[0] is False
    assert validate_restricted_channel_id(CHANNEL, user_id=OWNER, owner_id=OWNER)[0] is True

    run_command(owner_commands.cmd_togglechannel, f'/togglechannel {CHANNEL} off')
    assert validate_restricted_channel_id(CHANNEL, user_id=OWNER + 1, owner_id=OWNER)[0] is True
    run_command(owner_commands.cmd_togglechannel, f'/togglechannel {CHANNEL} on')
    assert validate_restricted_channel_id(CHANNEL, user_id=OWNER + 1, owner_id=OWNER)[0] is False


def test_channels_list_shows_copy_target_only_when_set(monitor):
    run_command(owner_commands.cmd_addchannel, f'/addchannel {CHANNEL} Kurs')
    run_command(owner_commands.cmd_addchannel, '/addchannel -1001111111111 555 Boshqa')
    reply = run_command(owner_commands.cmd_channels, '/channels')
    first, second = reply.split('\n2. ')
    assert 'Kurs' in first and 'Nusxa' not in first
    assert 'Nusxa → `555`' in second


def test_protection_only_entry_survives_reload_without_target_field(monitor):
    asyncio.run(monitor.add_channel(CHANNEL, label='Kurs'))
    reloaded = ChannelMonitor()
    reloaded.load()
    assert reloaded.get_channel(CHANNEL).target_chat_id == 0
    assert MonitoredChannel.from_dict({'channel_id': CHANNEL}).target_chat_id == 0


@pytest.mark.parametrize('target, copied', [(0, False), (555, True)])
def test_new_posts_are_copied_only_when_a_target_is_set(monitor, monkeypatch, target, copied):
    process = AsyncMock(return_value=True)
    monkeypatch.setattr(save, '_process_monitored_channel_message', process)
    asyncio.run(monitor.add_channel(CHANNEL, target))
    post = SimpleNamespace(id=10, outgoing=False, media_group_id=None,
                           chat=SimpleNamespace(id=CHANNEL), from_user=None)
    asyncio.run(save.monitored_channel_handler(None, post))
    assert process.await_count == (1 if copied else 0)
