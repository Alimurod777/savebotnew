"""Majburiy obuna: foydalanuvchi so'rovi, "Tekshirish" tugmasi va owner buyrug'i.

    /forcesub                              — holat va kanallar ro'yxati
    /forcesub add <kanal> [havola] [nom]   — kanal qo'shish
    /forcesub remove <kanal|tartib raqami> — kanalni olib tashlash
    /forcesub on|off                       — tekshiruvni yoqish/o'chirish
"""
from __future__ import annotations

import logging
from typing import List

from wzgram import Client, filters
from wzgram.enums import ChatMemberStatus, ParseMode
from wzgram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from config import OWNER_ID
from core.force_subscription import ForceSubChannel, force_subscription, parse_chat_reference
from core.owner_settings import persist_owner_change
from core.reply_compat import build_link_preview_kwargs
from TechVJ.lang import get_string

logger = logging.getLogger(__name__)

CHECK_CALLBACK = 'force_sub_check'


def _keyboard(user_id: int, missing: List[ForceSubChannel]) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(
        f"➕ {channel.title or get_string(user_id, 'force_sub_channel')}", url=channel.invite_link,
    )] for channel in missing]
    rows.append([InlineKeyboardButton(get_string(user_id, 'force_sub_check'), callback_data=CHECK_CALLBACK)])
    return InlineKeyboardMarkup(rows)


async def _report_problems(client: Client) -> None:
    """Tell the owner once when a channel cannot be checked; never fatal."""
    while force_subscription.alerts:
        chat_id, error = force_subscription.alerts.pop()
        try:
            await client.send_message(
                OWNER_ID,
                f"⚠️ Majburiy obuna: {chat_id} kanalini tekshirib bo'lmadi ({error}).\n"
                "Bot shu kanalda admin ekanini tekshiring. Tuzatilguncha bu kanal "
                "foydalanuvchilardan talab qilinmaydi.",
                parse_mode=ParseMode.DISABLED,
            )
        except Exception as send_error:
            logger.warning('Force subscription owner alert failed: %s', type(send_error).__name__)


async def check_force_sub(client: Client, message: Message) -> bool:
    """True when the sender may use the bot; otherwise sends the join prompt."""
    user = getattr(message, 'from_user', None)
    if not user or user.id == OWNER_ID or not force_subscription.active:
        return True
    missing = await force_subscription.missing(client, user.id)
    await _report_problems(client)
    if not missing:
        return True
    await message.reply(
        get_string(user.id, 'force_sub_prompt'),
        reply_markup=_keyboard(user.id, missing),
        parse_mode=ParseMode.DISABLED,
    )
    return False


@Client.on_callback_query(filters.regex(rf'^{CHECK_CALLBACK}$'))
async def force_sub_callback_handler(client: Client, query: CallbackQuery):
    user_id = query.from_user.id
    missing = await force_subscription.missing(client, user_id, use_cache=False)
    await _report_problems(client)
    if missing:
        await query.answer(get_string(user_id, 'force_sub_missing', count=len(missing)), show_alert=True)
        try:
            await query.message.edit_reply_markup(_keyboard(user_id, missing))
        except Exception:
            pass
        return
    await query.answer(get_string(user_id, 'force_sub_ok'), show_alert=True)
    try:
        await query.message.edit_text(get_string(user_id, 'force_sub_ok'), parse_mode=ParseMode.DISABLED)
    except Exception:
        pass


# ── Owner command ────────────────────────────────────────────────

USAGE = (
    "Majburiy obuna buyruqlari:\n"
    "/forcesub — holat va kanallar ro'yxati\n"
    "/forcesub add <kanal> [havola] [nom] — kanal qo'shish\n"
    "/forcesub remove <kanal yoki tartib raqami> — olib tashlash\n"
    "/forcesub on|off — tekshiruvni yoqish/o'chirish\n\n"
    "Kanal: @username, -100... ID yoki t.me/username.\n"
    "Bot kanalda admin bo'lishi kerak. Yopiq kanal uchun havola (https://t.me/+...) bering "
    "yoki botga taklif havolasi yaratish huquqini bering.\n\n"
    "Misol: /forcesub add @mening_kanalim"
)


def _status_text() -> str:
    state = "yoqilgan ✅" if force_subscription.enabled else "o'chirilgan ❌"
    lines = [f"🔒 Majburiy obuna: {state}"]
    if not force_subscription.channels:
        lines.append("Kanal qo'shilmagan, shuning uchun hech kim tekshirilmaydi.")
    for index, channel in enumerate(force_subscription.channels, 1):
        problem = force_subscription.problems.get(channel.chat_id)
        mark = f" — ⚠️ tekshirib bo'lmayapti ({problem[0]})" if problem else ""
        lines.append(f"{index}. {channel.title or 'Kanal'} ({channel.chat_id}){mark}\n   {channel.invite_link}")
    lines.append("\n" + USAGE)
    return "\n".join(lines)


async def _add_channel(client: Client, arguments: List[str]) -> str:
    reference = parse_chat_reference(arguments[0])
    if reference is None:
        return "❌ Kanalni @username, -100... ID yoki t.me/username ko'rinishida bering."
    rest = arguments[1:]
    link = ''
    if rest and rest[0].startswith(('https://t.me/', 'http://t.me/', 't.me/')):
        link = rest[0] if rest[0].startswith('http') else f'https://{rest[0]}'
        rest = rest[1:]
    title = ' '.join(rest).strip()

    try:
        chat = await client.get_chat(reference)
        me = getattr(client, 'me', None) or await client.get_me()
        member = await client.get_chat_member(chat.id, me.id)
    except Exception as error:
        return (f"❌ Kanal topilmadi yoki bot unga kira olmayapti ({type(error).__name__}).\n"
                "Avval botni kanalga admin qiling.")
    if member.status not in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER):
        return "❌ Bot bu kanalda admin emas. Admin qilib, qayta urinib ko'ring."

    username = getattr(chat, 'username', None)
    if not link and username:
        link = f'https://t.me/{username}'
    if not link:
        link = getattr(chat, 'invite_link', None) or ''
    if not link:
        try:
            link = (await client.create_chat_invite_link(chat.id)).invite_link
        except Exception as error:
            logger.info('Force subscription invite link not created: %s', type(error).__name__)
    if not link:
        return ("❌ Bu yopiq kanal va bot taklif havolasi yarata olmadi.\n"
                "Havolani o'zingiz bering: /forcesub add <kanal> https://t.me/+... [nom]")

    channel = ForceSubChannel(int(chat.id), title or getattr(chat, 'title', None) or '', link)
    force_subscription.add(channel)
    state = "" if force_subscription.enabled else "\n⚠️ Tekshiruv o'chirilgan: /forcesub on"
    return (f"✅ Majburiy kanal qo'shildi\n\n{channel.title or 'Kanal'} ({channel.chat_id})\n"
            f"{channel.invite_link}\n\nFoydalanuvchilar a'zo bo'lmaguncha botdan foydalana olmaydi.{state}")


def _remove_channel(argument: str) -> str:
    chat_id = None
    if argument.isdigit() and 1 <= int(argument) <= len(force_subscription.channels):
        chat_id = force_subscription.channels[int(argument) - 1].chat_id
    else:
        reference = parse_chat_reference(argument)
        if isinstance(reference, int):
            chat_id = reference
        elif isinstance(reference, str):
            wanted = f'https://t.me/{reference[1:]}'.lower()
            chat_id = next((channel.chat_id for channel in force_subscription.channels
                            if channel.invite_link.lower() == wanted), None)
    if chat_id is None or not force_subscription.remove(chat_id):
        return "❌ Bunday majburiy kanal topilmadi. Ro'yxat: /forcesub"
    return f"✅ Kanal {chat_id} majburiy obunadan olib tashlandi."


@Client.on_message(filters.command("forcesub") & filters.private)
@persist_owner_change
async def cmd_forcesub(client: Client, message: Message):
    if not message.from_user or message.from_user.id != OWNER_ID:
        return
    parts = str(message.text or '').split()
    action = parts[1].lower() if len(parts) > 1 else 'status'

    if action == 'add' and len(parts) > 2:
        text = await _add_channel(client, parts[2:])
    elif action in ('remove', 'del', 'delete') and len(parts) == 3:
        text = _remove_channel(parts[2])
    elif action in ('on', 'off') and len(parts) == 2:
        force_subscription.set_enabled(action == 'on')
        text = "✅ Majburiy obuna yoqildi." if action == 'on' else "✅ Majburiy obuna o'chirildi."
        if action == 'on' and not force_subscription.channels:
            text += "\nKanal hali qo'shilmagan: /forcesub add <kanal>"
    elif action == 'status' and len(parts) == 1:
        text = _status_text()
    else:
        text = USAGE
    await message.reply(text, parse_mode=ParseMode.DISABLED, **build_link_preview_kwargs(is_disabled=True))
