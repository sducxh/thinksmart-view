"""Answer current time/date questions directly instead of asking the LLM.

Model history and long-term memory are useful for continuity, but clock times in them are
historical facts. Small models can anchor on those stale times even when the live system
prompt contains the correct clock, so these exact commands are handled before model intent
analysis and are deliberately not written into the model dialogue.
"""

import asyncio
import re
import time
import uuid
from datetime import datetime
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

if TYPE_CHECKING:
    from core.connection import ConnectionHandler


LOCAL_TZ = ZoneInfo("Asia/Shanghai")
_STRIP = re.compile(r"[\s，。！？、,.!?；;：:~～\"'“”‘’…]+")
_POLITE = re.compile(
    r"^(?:请问一下|请问|问一下|告诉我|你能告诉我|帮我看一下|查一下|看一下|帮我报一下|报一下)"
)

_TIME_QUERIES = {
    "时间", "几点", "几点了", "几点钟", "几点钟了",
    "现在几点", "现在几点了", "现在几点钟", "现在几点钟了", "现在几时", "现在几时了",
    "当前几点", "现在多少点", "现在什么时候", "现在什么时候了",
    "当前时间", "现在时间", "现在什么时间", "现在是什么时间", "现在时间是多少",
    "当前的时间", "现在的时间", "现在时间多少", "现在几点现在",
    "看一下现在的时间", "现在的时间是多少", "报个时间",
}
_DATE_QUERIES = {
    "今天几号", "今天多少号", "今天日期", "今天的日期", "今天是什么日期",
    "今天几月几号", "今天星期几", "今天周几", "今天是星期几", "今天是周几",
    "今天是什么日子", "当前日期", "现在的日期",
}
_FOLLOW_QUERIES = {"现在呢", "再报一次", "再说一遍", "现在是多少"}
_WEEKDAYS = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")
_FOLLOW_TTL = 120.0


def normalize(text: str) -> str:
    value = _STRIP.sub("", text or "")
    value = _POLITE.sub("", value)
    return value.removeprefix("现在是")


def is_time_query(text: str) -> bool:
    return normalize(text) in _TIME_QUERIES


def is_date_query(text: str) -> bool:
    return normalize(text) in _DATE_QUERIES


def _spoken_number(value: int) -> str:
    digits = "零一二三四五六七八九"
    if value < 10:
        return digits[value]
    if value < 20:
        return "十" + (digits[value % 10] if value % 10 else "")
    return digits[value // 10] + "十" + (digits[value % 10] if value % 10 else "")


def current_time_reply(now: datetime = None) -> str:
    now = now or datetime.now(LOCAL_TZ)
    hour = now.hour
    if hour < 5:
        period = "凌晨"
    elif hour < 8:
        period = "早上"
    elif hour < 12:
        period = "上午"
    elif hour < 13:
        period = "中午"
    elif hour < 18:
        period = "下午"
    else:
        period = "晚上"
    hour12 = hour % 12 or 12
    spoken_hour = "两" if hour12 == 2 else _spoken_number(hour12)
    if now.minute == 0:
        minute = "整"
    elif now.minute < 10:
        minute = f"零{_spoken_number(now.minute)}分"
    else:
        minute = f"{_spoken_number(now.minute)}分"
    return f"现在是{period}{spoken_hour}点{minute}"


def current_date_reply(now: datetime = None) -> str:
    now = now or datetime.now(LOCAL_TZ)
    return f"今天是{now.year}年{now.month}月{now.day}日，{_WEEKDAYS[now.weekday()]}"


async def _speak(conn: "ConnectionHandler", heard: str, reply: str) -> bool:
    """Speak directly without adding either side to the model dialogue/history."""
    from core.handle.sendAudioHandle import send_stt_message
    from core.providers.tts.dto.dto import ContentType, SentenceType, TTSMessageDTO

    deadline = time.monotonic() + 3.0
    while not conn.tts and time.monotonic() < deadline:
        await asyncio.sleep(0.1)
    if not conn.tts:
        return False

    await send_stt_message(conn, heard)
    conn.client_abort = False
    conn.sentence_id = str(uuid.uuid4().hex)
    conn.tts.store_tts_text(conn.sentence_id, reply)
    conn.tts.tts_text_queue.put(TTSMessageDTO(
        sentence_id=conn.sentence_id,
        sentence_type=SentenceType.FIRST,
        content_type=ContentType.ACTION,
    ))
    conn.tts.tts_one_sentence(conn, ContentType.TEXT, content_detail=reply)
    conn.tts.tts_text_queue.put(TTSMessageDTO(
        sentence_id=conn.sentence_id,
        sentence_type=SentenceType.LAST,
        content_type=ContentType.ACTION,
    ))
    return True


def _follow_kind(conn) -> str:
    state = getattr(conn, "_last_direct_time_command", None)
    if not isinstance(state, tuple) or len(state) != 2:
        return ""
    kind, at = state
    return kind if isinstance(at, (int, float)) and time.monotonic() - at <= _FOLLOW_TTL else ""


async def handle(conn: "ConnectionHandler", text: str) -> bool:
    """Return True when a current time/date command was answered directly."""
    if not isinstance(text, str) or text.lstrip().startswith("{"):
        return False
    kind = "time" if is_time_query(text) else ("date" if is_date_query(text) else "")
    if not kind and normalize(text) in _FOLLOW_QUERIES:
        kind = _follow_kind(conn)
    if not kind:
        return False
    reply = current_time_reply() if kind == "time" else current_date_reply()
    if not await _speak(conn, text, reply):
        return False
    conn._last_direct_time_command = (kind, time.monotonic())
    return True
