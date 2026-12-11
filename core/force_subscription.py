"""Majburiy obuna: owner belgilagan kanallarga a'zolikni tekshirish.

Sozlama `data/force_sub.json` da saqlanadi va owner buyrug'i (`/forcesub`)
orqali boshqariladi; UI va buyruqlar `TechVJ/force_sub_handler.py` da.

Tekshiruv bot client orqali `get_chat_member` bilan bajariladi, shuning uchun
bot har bir kanalda admin bo'lishi kerak. Kanal sozlamasi buzilgan bo'lsa
(bot admin emas, kanal topilmadi) foydalanuvchi bloklanmaydi: o'sha kanal
o'tkazib yuboriladi va muammo `problems` da qayd etiladi.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Optional, Union

from wzgram.enums import ChatMemberStatus
from wzgram.errors import UserNotParticipant

logger = logging.getLogger(__name__)

SETTINGS_PATH = Path('data/force_sub.json')
# Only a confirmed subscription is remembered, so "Tekshirish" always rechecks.
CACHE_TTL = 300
CACHE_LIMIT = 50_000
PROBLEM_LOG_INTERVAL = 3600

_MEMBER_STATUSES = frozenset({
    ChatMemberStatus.OWNER,
    ChatMemberStatus.ADMINISTRATOR,
    ChatMemberStatus.MEMBER,
})


@dataclass(frozen=True)
class ForceSubChannel:
    chat_id: int
    title: str = ''
    invite_link: str = ''

    @classmethod
    def from_dict(cls, data: dict) -> 'ForceSubChannel':
        chat_id = data['chat_id']
        if type(chat_id) is not int:
            raise ValueError('Invalid force subscription chat id')
        return cls(chat_id, str(data.get('title') or ''), str(data.get('invite_link') or ''))


class ForceSubscription:
    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path else SETTINGS_PATH
        self.enabled = True
        self.channels: List[ForceSubChannel] = []
        # user_id -> monotonic expiry of a confirmed subscription
        self._confirmed: Dict[int, float] = {}
        # chat_id -> (error name, monotonic time last logged)
        self.problems: Dict[int, tuple] = {}
        # Newly seen problems waiting to be reported to the owner.
        self.alerts: List[tuple] = []

    # ── Storage ──────────────────────────────────────────────────

    def load(self) -> None:
        self._confirmed.clear()
        self.problems.clear()
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            self.enabled = data.get('enabled', True) is True
            self.channels = [ForceSubChannel.from_dict(item) for item in data.get('channels', [])]
        except FileNotFoundError:
            self.enabled, self.channels = True, []
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            # A damaged file must not lock every user out of the bot.
            logger.warning('Cannot read force subscription settings; check disabled')
            self.enabled, self.channels = False, []

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix='.force_sub-', dir=str(self.path.parent))
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as output:
                json.dump({'enabled': self.enabled,
                           'channels': [asdict(channel) for channel in self.channels]},
                          output, ensure_ascii=False)
                output.flush()
                os.fsync(output.fileno())
            os.replace(name, self.path)
        finally:
            if os.path.exists(name):
                os.unlink(name)
        self._confirmed.clear()
        self.problems.clear()

    def add(self, channel: ForceSubChannel) -> None:
        self.channels = [item for item in self.channels if item.chat_id != channel.chat_id] + [channel]
        self._save()

    def remove(self, chat_id: int) -> bool:
        kept = [item for item in self.channels if item.chat_id != chat_id]
        if len(kept) == len(self.channels):
            return False
        self.channels = kept
        self._save()
        return True

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)
        self._save()

    @property
    def active(self) -> bool:
        return self.enabled and bool(self.channels)

    # ── Membership check ─────────────────────────────────────────

    async def _is_member(self, bot, user_id: int, channel: ForceSubChannel) -> bool:
        try:
            member = await bot.get_chat_member(channel.chat_id, user_id)
        except UserNotParticipant:
            return False
        except Exception as error:
            # Bot is not an admin there, the channel is gone, or Telegram is
            # rate limiting: none of these is the user's fault.
            self._note_problem(channel.chat_id, error)
            return True
        self.problems.pop(channel.chat_id, None)
        if member.status in _MEMBER_STATUSES:
            return True
        return member.status == ChatMemberStatus.RESTRICTED and bool(getattr(member, 'is_member', False))

    def _note_problem(self, chat_id: int, error: Exception) -> None:
        name = type(error).__name__
        now = time.monotonic()
        previous = self.problems.get(chat_id)
        if previous and previous[0] == name and now - previous[1] < PROBLEM_LOG_INTERVAL:
            return
        self.problems[chat_id] = (name, now)
        self.alerts.append((chat_id, name))
        logger.warning('Force subscription check skipped for %s: %s', chat_id, name)

    async def missing(self, bot, user_id: int, use_cache: bool = True) -> List[ForceSubChannel]:
        """Channels the user still has to join; empty when access is allowed."""
        if not self.active:
            return []
        now = time.monotonic()
        if use_cache and self._confirmed.get(user_id, 0) > now:
            return []
        missing = [channel for channel in list(self.channels)
                   if not await self._is_member(bot, user_id, channel)]
        if missing:
            self._confirmed.pop(user_id, None)
            return missing
        if len(self._confirmed) >= CACHE_LIMIT:
            self._confirmed = {uid: expiry for uid, expiry in self._confirmed.items() if expiry > now}
            if len(self._confirmed) >= CACHE_LIMIT:
                self._confirmed.clear()
        self._confirmed[user_id] = now + CACHE_TTL
        return []


def parse_chat_reference(raw: str) -> Optional[Union[int, str]]:
    """Owner input to a get_chat argument: -100 id, bare id, @username or t.me link."""
    value = raw.strip()
    for prefix in ('https://t.me/', 'http://t.me/', 't.me/'):
        if value.startswith(prefix):
            value = value[len(prefix):].strip('/')
            break
    if not value or value.startswith('+') or '/' in value:
        return None
    try:
        number = int(value)
    except ValueError:
        return value if value.startswith('@') else f'@{value}'
    if number > 0:
        return int(f'-100{number}')
    return number


force_subscription = ForceSubscription()
force_subscription.load()
