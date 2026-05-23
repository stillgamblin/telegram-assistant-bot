from __future__ import annotations

import logging
import os
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Iterator
from urllib.parse import parse_qs, unquote, urlparse
from zoneinfo import ZoneInfo

import aiohttp
from dotenv import load_dotenv
from openai import AsyncOpenAI
from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import Application, CommandHandler, ContextTypes


HELP_TEXT = """
Personal assistant commands:

/whoami - show your Telegram user ID
/note text #tag - save a quick note
/notes optional search words - search saved notes or show recent notes
/remind 30m message - set a reminder
/remind tomorrow 09:00 message - set a reminder for tomorrow
/reminders - list upcoming reminders
/coin bitcoin usd - get CoinGecko price
/tv BTCUSDT - get a TradingView chart link
/risk 1000 1 65000 64000 68000 - position size from account, risk %, entry, stop, optional target
/ask question - ask GPT when OPENAI_API_KEY is set
/web query - web search; works without a paid key
/x query - public X/Twitter search; works without a paid key
""".strip()


@dataclass(frozen=True)
class Settings:
    telegram_bot_token: str
    database_path: str
    timezone_name: str
    allowed_user_ids: set[int]
    openai_api_key: str | None
    openai_model: str
    tavily_api_key: str | None
    x_bearer_token: str | None

    @property
    def timezone(self) -> ZoneInfo:
        return ZoneInfo(self.timezone_name)


@dataclass(frozen=True)
class Note:
    id: int
    user_id: int
    text: str
    tags: str
    created_at: str


@dataclass(frozen=True)
class Reminder:
    id: int
    user_id: int
    chat_id: int
    text: str
    remind_at: str
    created_at: str
    sent_at: str | None


@dataclass(frozen=True)
class RiskResult:
    risk_amount: float
    position_size: float
    notional_value: float
    reward_to_risk: float | None


class ReminderParseError(ValueError):
    pass


class Database:
    def __init__(self, path: str) -> None:
        self.path = Path(path)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def migrate(self) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    text TEXT NOT NULL,
                    tags TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts
                USING fts5(text, tags, content='notes', content_rowid='id')
                """
            )
            conn.execute(
                """
                CREATE TRIGGER IF NOT EXISTS notes_ai AFTER INSERT ON notes BEGIN
                    INSERT INTO notes_fts(rowid, text, tags) VALUES (new.id, new.text, new.tags);
                END
                """
            )
            conn.execute(
                """
                CREATE TRIGGER IF NOT EXISTS notes_ad AFTER DELETE ON notes BEGIN
                    INSERT INTO notes_fts(notes_fts, rowid, text, tags)
                    VALUES('delete', old.id, old.text, old.tags);
                END
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    chat_id INTEGER NOT NULL,
                    text TEXT NOT NULL,
                    remind_at TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    sent_at TEXT
                )
                """
            )

    def add_note(self, user_id: int, text: str, tags: list[str]) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self.connect() as conn:
            cursor = conn.execute(
                "INSERT INTO notes (user_id, text, tags, created_at) VALUES (?, ?, ?, ?)",
                (user_id, text, ",".join(tags), now),
            )
            return int(cursor.lastrowid)

    def search_notes(self, user_id: int, query: str, limit: int = 10) -> list[Note]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT n.* FROM notes n
                JOIN notes_fts fts ON fts.rowid = n.id
                WHERE n.user_id = ? AND notes_fts MATCH ?
                ORDER BY bm25(notes_fts)
                LIMIT ?
                """,
                (user_id, query, limit),
            ).fetchall()
        return [Note(**dict(row)) for row in rows]

    def recent_notes(self, user_id: int, limit: int = 10) -> list[Note]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM notes WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
        return [Note(**dict(row)) for row in rows]

    def add_reminder(self, user_id: int, chat_id: int, text: str, remind_at: datetime) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self.connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO reminders (user_id, chat_id, text, remind_at, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (user_id, chat_id, text, remind_at.astimezone(timezone.utc).isoformat(), now),
            )
            return int(cursor.lastrowid)

    def pending_reminders(self, now: datetime) -> list[Reminder]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM reminders
                WHERE sent_at IS NULL AND remind_at <= ?
                ORDER BY remind_at ASC
                LIMIT 25
                """,
                (now.astimezone(timezone.utc).isoformat(),),
            ).fetchall()
        return [Reminder(**dict(row)) for row in rows]

    def upcoming_reminders(self, user_id: int, limit: int = 10) -> list[Reminder]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM reminders
                WHERE user_id = ? AND sent_at IS NULL
                ORDER BY remind_at ASC
                LIMIT ?
                """,
                (user_id, limit),
            ).fetchall()
        return [Reminder(**dict(row)) for row in rows]

    def mark_reminder_sent(self, reminder_id: int) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self.connect() as conn:
            conn.execute("UPDATE reminders SET sent_at = ? WHERE id = ?", (now, reminder_id))


class DuckDuckGoParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.results: list[dict[str, str]] = []
        self._in_result = False
        self._in_link = False
        self._in_snippet = False
        self._result_depth = 0
        self._current_title: list[str] = []
        self._current_snippet: list[str] = []
        self._current_url = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attrs_dict = {key: value or "" for key, value in attrs}
        class_name = attrs_dict.get("class", "")
        if tag == "div" and "result" in class_name:
            self._in_result = True
            self._result_depth = 1
            self._current_title = []
            self._current_snippet = []
            self._current_url = ""
        elif self._in_result and tag == "div":
            self._result_depth += 1
        if self._in_result and tag == "a" and "result__a" in class_name:
            self._in_link = True
            self._current_url = clean_duckduckgo_url(attrs_dict.get("href", ""))
        if self._in_result and tag in {"a", "div"} and "result__snippet" in class_name:
            self._in_snippet = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "a":
            self._in_link = False
        if tag in {"a", "div"}:
            self._in_snippet = False
        if tag == "div" and self._in_result:
            self._result_depth -= 1
            if self._result_depth > 0:
                return
            title = " ".join("".join(self._current_title).split())
            snippet = " ".join("".join(self._current_snippet).split())
            if title and self._current_url:
                self.results.append({"title": title, "url": self._current_url, "content": snippet})
            self._in_result = False

    def handle_data(self, data: str) -> None:
        if self._in_link:
            self._current_title.append(data)
        if self._in_snippet:
            self._current_snippet.append(data)


def clean_duckduckgo_url(url: str) -> str:
    decoded = unescape(url)
    parsed = urlparse(decoded)
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        uddg = parse_qs(parsed.query).get("uddg", [""])[0]
        return unquote(uddg) if uddg else decoded
    return decoded


def optional_env(name: str) -> str | None:
    value = os.getenv(name, "").strip()
    return value or None


def allowed_user_ids() -> set[int]:
    raw = os.getenv("ALLOWED_USER_IDS", "").strip()
    if not raw:
        return set()
    return {int(item.strip()) for item in raw.split(",") if item.strip()}


def load_settings() -> Settings:
    load_dotenv()
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is missing. Copy .env.example to .env and add your token.")

    return Settings(
        telegram_bot_token=token,
        database_path=os.getenv("DATABASE_PATH", "assistant.db").strip() or "assistant.db",
        timezone_name=os.getenv("BOT_TIMEZONE", "Africa/Lagos").strip() or "Africa/Lagos",
        allowed_user_ids=allowed_user_ids(),
        openai_api_key=optional_env("OPENAI_API_KEY"),
        openai_model=os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini",
        tavily_api_key=optional_env("TAVILY_API_KEY"),
        x_bearer_token=optional_env("X_BEARER_TOKEN"),
    )


def parse_reminder(raw: str, bot_timezone: ZoneInfo) -> tuple[datetime, str]:
    text = raw.strip()
    if not text:
        raise ReminderParseError("Use /remind 30m check BTC or /remind 2026-05-23 18:30 check chart.")

    relative = re.match(r"^(?P<num>\d+)\s*(?P<unit>m|min|mins|h|hr|hrs|d|day|days)\s+(?P<msg>.+)$", text, re.I)
    if relative:
        amount = int(relative.group("num"))
        unit = relative.group("unit").lower()
        message = relative.group("msg").strip()
        if unit.startswith("m"):
            delta = timedelta(minutes=amount)
        elif unit.startswith("h"):
            delta = timedelta(hours=amount)
        else:
            delta = timedelta(days=amount)
        return datetime.now(bot_timezone) + delta, message

    absolute = re.match(
        r"^(?P<date>\d{4}-\d{2}-\d{2})\s+(?P<time>\d{1,2}:\d{2})\s+(?P<msg>.+)$",
        text,
        re.I,
    )
    if absolute:
        dt = datetime.strptime(f"{absolute.group('date')} {absolute.group('time')}", "%Y-%m-%d %H:%M")
        return dt.replace(tzinfo=bot_timezone), absolute.group("msg").strip()

    tomorrow = re.match(r"^tomorrow\s+(?P<time>\d{1,2}:\d{2})\s+(?P<msg>.+)$", text, re.I)
    if tomorrow:
        hour, minute = [int(part) for part in tomorrow.group("time").split(":")]
        today = datetime.now(bot_timezone)
        dt = (today + timedelta(days=1)).replace(hour=hour, minute=minute, second=0, microsecond=0)
        return dt, tomorrow.group("msg").strip()

    raise ReminderParseError("I could not read that time. Try /remind 45m review ETH or /remind tomorrow 09:00 journal.")


def calculate_position(account_size: float, risk_percent: float, entry: float, stop: float, target: float | None) -> RiskResult:
    if account_size <= 0:
        raise ValueError("Account size must be greater than 0.")
    if risk_percent <= 0:
        raise ValueError("Risk percent must be greater than 0.")
    if entry <= 0 or stop <= 0:
        raise ValueError("Entry and stop must be greater than 0.")
    stop_distance = abs(entry - stop)
    if stop_distance == 0:
        raise ValueError("Entry and stop cannot be the same.")

    risk_amount = account_size * (risk_percent / 100)
    position_size = risk_amount / stop_distance
    notional_value = position_size * entry
    reward_to_risk = abs(target - entry) / stop_distance if target is not None else None
    return RiskResult(risk_amount, position_size, notional_value, reward_to_risk)


class PersonalAssistantBot:
    def __init__(self, settings: Settings, db: Database) -> None:
        self.settings = settings
        self.db = db

    def allowed(self, update: Update) -> bool:
        if not self.settings.allowed_user_ids:
            return True
        user = update.effective_user
        return bool(user and user.id in self.settings.allowed_user_ids)

    async def guard(self, update: Update) -> bool:
        if self.allowed(update):
            return True
        if update.effective_message:
            await update.effective_message.reply_text("This assistant is private.")
        return False

    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await self.guard(update):
            return
        await update.effective_message.reply_text(HELP_TEXT)

    async def whoami(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if update.effective_user:
            await update.effective_message.reply_text(f"Your Telegram user ID is `{update.effective_user.id}`.", parse_mode=ParseMode.MARKDOWN)

    async def note(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await self.guard(update):
            return
        text = " ".join(context.args).strip()
        if not text:
            await update.effective_message.reply_text("Use /note your note text #optional_tag")
            return
        tags = [word[1:].lower() for word in text.split() if word.startswith("#") and len(word) > 1]
        note_id = self.db.add_note(update.effective_user.id, text, tags)
        await update.effective_message.reply_text(f"Saved note #{note_id}.")

    async def notes(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await self.guard(update):
            return
        query = " ".join(context.args).strip()
        if query:
            try:
                notes = self.db.search_notes(update.effective_user.id, query)
            except Exception:
                notes = self.db.recent_notes(update.effective_user.id)
        else:
            notes = self.db.recent_notes(update.effective_user.id)
        if not notes:
            await update.effective_message.reply_text("No notes found yet.")
            return
        lines = [f"#{note.id} [{note.created_at[:10]}] {note.text}" for note in notes]
        await update.effective_message.reply_text("\n\n".join(lines))

    async def remind(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await self.guard(update):
            return
        try:
            remind_at, text = parse_reminder(" ".join(context.args), self.settings.timezone)
        except ReminderParseError as exc:
            await update.effective_message.reply_text(str(exc))
            return
        reminder_id = self.db.add_reminder(update.effective_user.id, update.effective_chat.id, text, remind_at)
        when = remind_at.astimezone(self.settings.timezone).strftime("%Y-%m-%d %H:%M %Z")
        await update.effective_message.reply_text(f"Reminder #{reminder_id} set for {when}.")

    async def reminders(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await self.guard(update):
            return
        reminders = self.db.upcoming_reminders(update.effective_user.id)
        if not reminders:
            await update.effective_message.reply_text("No upcoming reminders.")
            return
        lines = []
        for reminder in reminders:
            dt = datetime.fromisoformat(reminder.remind_at).astimezone(self.settings.timezone)
            lines.append(f"#{reminder.id} {dt:%Y-%m-%d %H:%M} - {reminder.text}")
        await update.effective_message.reply_text("\n".join(lines))

    async def coin(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await self.guard(update):
            return
        coin_id = context.args[0] if context.args else "bitcoin"
        currency = context.args[1] if len(context.args) > 1 else "usd"
        try:
            data = await coin_price(coin_id, currency)
            price = data[currency.lower()]
            change = data.get(f"{currency.lower()}_24h_change")
        except Exception as exc:
            await update.effective_message.reply_text(f"Coin lookup failed: {exc}")
            return
        change_text = f"\n24h change: {change:.2f}%" if isinstance(change, (int, float)) else ""
        await update.effective_message.reply_text(f"{coin_id.title()}: {price:,.6g} {currency.upper()}{change_text}")

    async def tradingview(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await self.guard(update):
            return
        symbol = (context.args[0] if context.args else "BTCUSDT").upper()
        if ":" not in symbol:
            symbol = f"BINANCE:{symbol}"
        await update.effective_message.reply_text(f"TradingView chart:\nhttps://www.tradingview.com/chart/?symbol={symbol}")

    async def risk(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await self.guard(update):
            return
        if len(context.args) not in {4, 5}:
            await update.effective_message.reply_text("Use /risk account_size risk_percent entry stop optional_target\nExample: /risk 1000 1 65000 64000 68000")
            return
        try:
            account, risk_percent, entry, stop = [float(value) for value in context.args[:4]]
            target = float(context.args[4]) if len(context.args) == 5 else None
            result = calculate_position(account, risk_percent, entry, stop, target)
        except ValueError as exc:
            await update.effective_message.reply_text(f"Risk calculation failed: {exc}")
            return
        lines = [
            f"Risk amount: {result.risk_amount:,.2f}",
            f"Position size: {result.position_size:,.6f} units",
            f"Notional value: {result.notional_value:,.2f}",
        ]
        if result.reward_to_risk is not None:
            lines.append(f"Reward:risk: {result.reward_to_risk:.2f}R")
        await update.effective_message.reply_text("\n".join(lines))

    async def ask(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await self.guard(update):
            return
        prompt = " ".join(context.args).strip()
        if not prompt:
            await update.effective_message.reply_text("Use /ask your question")
            return
        await update.effective_message.reply_text("Thinking...")
        answer = await ask_gpt(prompt, self.settings)
        await update.effective_message.reply_text(answer[:3900])

    async def web(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await self.guard(update):
            return
        query = " ".join(context.args).strip()
        if not query:
            await update.effective_message.reply_text("Use /web your search query")
            return
        result = await web_search(query, self.settings)
        await update.effective_message.reply_text(result[:3900])

    async def x(self, update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        if not await self.guard(update):
            return
        query = " ".join(context.args).strip()
        if not query:
            await update.effective_message.reply_text("Use /x your search query")
            return
        result = await x_search(query, self.settings)
        await update.effective_message.reply_text(result[:3900])

    async def reminder_worker(self, context: ContextTypes.DEFAULT_TYPE) -> None:
        for reminder in self.db.pending_reminders(datetime.now(timezone.utc)):
            await context.bot.send_message(reminder.chat_id, f"Reminder: {reminder.text}")
            self.db.mark_reminder_sent(reminder.id)


async def coin_price(coin_id: str, currency: str = "usd") -> dict:
    url = "https://api.coingecko.com/api/v3/simple/price"
    params = {"ids": coin_id.lower(), "vs_currencies": currency.lower(), "include_24hr_change": "true"}
    async with aiohttp.ClientSession() as session:
        async with session.get(url, params=params, timeout=15) as response:
            response.raise_for_status()
            data = await response.json()
    if coin_id.lower() not in data:
        raise ValueError(f"CoinGecko did not recognize '{coin_id}'. Try bitcoin, ethereum, solana, etc.")
    return data[coin_id.lower()]


async def ask_gpt(prompt: str, settings: Settings) -> str:
    if not settings.openai_api_key:
        return "OpenAI is not configured yet. Add OPENAI_API_KEY to your .env file to use /ask."
    client = AsyncOpenAI(api_key=settings.openai_api_key)
    response = await client.chat.completions.create(
        model=settings.openai_model,
        messages=[
            {
                "role": "system",
                "content": "You are a concise personal trading assistant. Be practical, clear, and careful. Do not present financial advice as certainty.",
            },
            {"role": "user", "content": prompt},
        ],
    )
    return response.choices[0].message.content or "No response."


async def web_search(query: str, settings: Settings) -> str:
    if not settings.tavily_api_key:
        return await duckduckgo_search(query)

    async with aiohttp.ClientSession() as session:
        async with session.post(
            "https://api.tavily.com/search",
            json={"api_key": settings.tavily_api_key, "query": query, "max_results": 5},
            timeout=20,
        ) as response:
            response.raise_for_status()
            data = await response.json()

    results = data.get("results", [])
    if not results:
        return "No web results found."
    lines = []
    for result in results[:5]:
        title = result.get("title", "Untitled")
        url = result.get("url", "")
        content = result.get("content", "")
        lines.append(f"- {title}\n  {url}\n  {content[:240]}")
    return "\n".join(lines)


async def x_search(query: str, settings: Settings) -> str:
    if not settings.x_bearer_token:
        return await duckduckgo_search(f"site:x.com OR site:twitter.com {query}")

    headers = {"Authorization": f"Bearer {settings.x_bearer_token}"}
    params = {"query": query, "max_results": 10, "tweet.fields": "created_at,author_id,public_metrics"}
    async with aiohttp.ClientSession(headers=headers) as session:
        async with session.get("https://api.twitter.com/2/tweets/search/recent", params=params, timeout=20) as response:
            response.raise_for_status()
            data = await response.json()

    tweets = data.get("data", [])
    if not tweets:
        return "No recent X posts found."
    return "\n\n".join(f"{tweet.get('created_at', '')}\n{tweet.get('text', '')}" for tweet in tweets[:5])


async def duckduckgo_search(query: str) -> str:
    headers = {"User-Agent": "Mozilla/5.0 (compatible; PersonalTelegramAssistant/1.0)"}
    async with aiohttp.ClientSession(headers=headers) as session:
        async with session.get("https://html.duckduckgo.com/html/", params={"q": query}, timeout=20) as response:
            response.raise_for_status()
            html = await response.text()

    parser = DuckDuckGoParser()
    parser.feed(html)
    results = parser.results[:5]
    if not results:
        return "No web results found. The free no-key search fallback may be rate-limited; try again later."

    lines = ["Free web search results:"]
    for result in results:
        lines.append(f"- {result['title']}\n  {result['url']}\n  {result['content'][:240]}")
    return "\n".join(lines)


def build_application() -> Application:
    settings = load_settings()
    db = Database(settings.database_path)
    db.migrate()
    bot = PersonalAssistantBot(settings, db)

    app = Application.builder().token(settings.telegram_bot_token).build()
    app.add_handler(CommandHandler("start", bot.start))
    app.add_handler(CommandHandler("help", bot.start))
    app.add_handler(CommandHandler("whoami", bot.whoami))
    app.add_handler(CommandHandler("note", bot.note))
    app.add_handler(CommandHandler("notes", bot.notes))
    app.add_handler(CommandHandler("remind", bot.remind))
    app.add_handler(CommandHandler("reminders", bot.reminders))
    app.add_handler(CommandHandler("coin", bot.coin))
    app.add_handler(CommandHandler("tv", bot.tradingview))
    app.add_handler(CommandHandler("risk", bot.risk))
    app.add_handler(CommandHandler("ask", bot.ask))
    app.add_handler(CommandHandler("web", bot.web))
    app.add_handler(CommandHandler("x", bot.x))
    app.job_queue.run_repeating(bot.reminder_worker, interval=30, first=5)
    return app


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    build_application().run_polling(allowed_updates=["message"])


if __name__ == "__main__":
    main()
