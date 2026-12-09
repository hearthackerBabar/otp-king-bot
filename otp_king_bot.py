import asyncio
import html
import logging
import os
import sqlite3
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import aiohttp
from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatMemberStatus, ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)
from dotenv import load_dotenv

# ==============================================================================
# CONFIGURATION
# ==============================================================================
load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
FIVESIM_API_KEY = os.getenv("FIVESIM_API_KEY", "").strip()
FORCE_CHANNEL = os.getenv("FORCE_CHANNEL", "@otpkingofficial").strip()
CHANNEL_URL = os.getenv("CHANNEL_URL", "https://t.me/otpkingofficial").strip()
SUPPORT_USERNAME = os.getenv("SUPPORT_USERNAME", "@otpkingofficial").strip()
ADMIN_IDS = {
    int(x.strip())
    for x in os.getenv("ADMIN_IDS", "").split(",")
    if x.strip().isdigit()
}
CURRENCY = os.getenv("CURRENCY", "RUB").strip()
PRICE_MULTIPLIER = float(os.getenv("PRICE_MULTIPLIER", "1.2"))
DB_PATH = os.getenv("DB_PATH", "otp_king.db").strip()

FIVESIM_BASE_URL = "https://5sim.net/v1"
SERVICES_PER_PAGE = 16
COUNTRIES_PER_PAGE = 12
CACHE_TTL_SECONDS = 600  # 10 minutes cache for 5sim catalog

POPULAR_SERVICES = [
    "whatsapp",
    "telegram",
    "google",
    "instagram",
    "facebook",
    "tiktok",
    "twitter",
    "discord",
    "microsoft",
    "amazon",
    "uber",
    "netflix",
    "snapchat",
    "paypal",
    "openai",
    "apple",
]

SERVICE_ICONS = {
    "whatsapp": "🟢",
    "telegram": "✈️",
    "google": "🔍",
    "instagram": "📸",
    "facebook": "📘",
    "tiktok": "🎵",
    "twitter": "🐦",
    "discord": "🎮",
    "microsoft": "🪟",
    "amazon": "📦",
    "uber": "🚗",
    "netflix": "🎬",
    "snapchat": "👻",
    "paypal": "💳",
    "openai": "🤖",
    "apple": "🍎",
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("otp_king")


# ==============================================================================
# DATABASE (SQLite)
# ==============================================================================
def init_db() -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                full_name TEXT,
                balance REAL DEFAULT 0.0,
                joined_at TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS orders (
                order_id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL,
                service TEXT NOT NULL,
                country TEXT NOT NULL,
                operator TEXT NOT NULL,
                phone TEXT NOT NULL,
                price REAL NOT NULL,
                status TEXT NOT NULL,
                sms_code TEXT DEFAULT '',
                created_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


def upsert_user(user_id: int, username: Optional[str], full_name: str) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            INSERT INTO users (user_id, username, full_name, balance, joined_at)
            VALUES (?, ?, ?, 0.0, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username = excluded.username,
                full_name = excluded.full_name
            """,
            (user_id, username or "", full_name, now),
        )
        conn.commit()


def get_user(user_id: int) -> Optional[Dict[str, Any]]:
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()
        return dict(row) if row else None


def get_balance(user_id: int) -> float:
    user = get_user(user_id)
    return float(user["balance"]) if user else 0.0


def change_balance(user_id: int, delta: float) -> float:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "UPDATE users SET balance = ROUND(balance + ?, 2) WHERE user_id = ?",
            (delta, user_id),
        )
        conn.commit()
        row = conn.execute("SELECT balance FROM users WHERE user_id = ?", (user_id,)).fetchone()
        return float(row[0]) if row else 0.0


def create_order_record(
    order_id: int,
    user_id: int,
    service: str,
    country: str,
    operator: str,
    phone: str,
    price: float,
    status: str = "PENDING",
) -> None:
    now = datetime.now(timezone.utc).isoformat()
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO orders
            (order_id, user_id, service, country, operator, phone, price, status, sms_code, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, '', ?)
            """,
            (order_id, user_id, service, country, operator, phone, price, status, now),
        )
        conn.commit()


def get_order_record(order_id: int) -> Optional[Dict[str, Any]]:
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
        return dict(row) if row else None


def update_order_status(order_id: int, status: str, sms_code: Optional[str] = None) -> None:
    with sqlite3.connect(DB_PATH) as conn:
        if sms_code is not None:
            conn.execute(
                "UPDATE orders SET status = ?, sms_code = ? WHERE order_id = ?",
                (status, sms_code, order_id),
            )
        else:
            conn.execute(
                "UPDATE orders SET status = ? WHERE order_id = ?",
                (status, order_id),
            )
        conn.commit()


def refund_order_once(order_id: int, new_status: str = "CANCELED") -> Tuple[bool, float]:
    """Atomically marks a PENDING order as canceled/timed out and refunds the user once."""
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
        if not row or row["status"] != "PENDING":
            return False, 0.0
        price = float(row["price"])
        user_id = int(row["user_id"])
        conn.execute(
            "UPDATE orders SET status = ? WHERE order_id = ? AND status = 'PENDING'",
            (new_status, order_id),
        )
        conn.execute(
            "UPDATE users SET balance = ROUND(balance + ?, 2) WHERE user_id = ?",
            (price, user_id),
        )
        conn.commit()
        return True, price


def get_user_orders(user_id: int, limit: int = 10) -> List[Dict[str, Any]]:
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT * FROM orders WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]


def get_stats() -> Tuple[int, int]:
    with sqlite3.connect(DB_PATH) as conn:
        users_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        orders_count = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        return int(users_count), int(orders_count)


# ==============================================================================
# 5SIM API CLIENT
# ==============================================================================
class FiveSimClient:
    def __init__(self, api_key: str) -> None:
        self.api_key = api_key
        self._services_cache: List[str] = []
        self._services_cache_ts: float = 0.0
        self._prices_cache: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}

    def _auth_headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
        }

    async def get_all_services(self) -> List[str]:
        now = time.time()
        if self._services_cache and (now - self._services_cache_ts) < CACHE_TTL_SECONDS:
            return self._services_cache

        services: List[str] = []
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"{FIVESIM_BASE_URL}/guest/products/any/any",
                    headers={"Accept": "application/json"},
                    timeout=aiohttp.ClientTimeout(total=15),
                ) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        if isinstance(data, dict):
                            services = [
                                k for k, v in data.items()
                                if isinstance(v, dict) and v.get("Qty", 0) > 0
                            ]
        except Exception as exc:
            logger.warning("Failed to fetch 5sim services: %s", exc)

        if not services:
            services = list(POPULAR_SERVICES)

        # Put popular services first, then the rest alphabetically
        popular_present = [s for s in POPULAR_SERVICES if s in services]
        others = sorted([s for s in services if s not in popular_present])
        ordered = popular_present + others

        self._services_cache = ordered
        self._services_cache_ts = now
        return ordered

    async def get_service_offers(self, service: str) -> List[Dict[str, Any]]:
        """Returns cheapest available operator per country for a given service."""
        now = time.time()
        cached = self._prices_cache.get(service)
        if cached and (now - cached[0]) < 120:
            return cached[1]

        offers: List[Dict[str, Any]] = []
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"{FIVESIM_BASE_URL}/guest/prices",
                    params={"product": service},
                    headers={"Accept": "application/json"},
                    timeout=aiohttp.ClientTimeout(total=15),
                ) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        # Structure: { product: { country: { operator: { cost, count, rate } } } }
                        product_map = data.get(service, {}) if isinstance(data, dict) else {}
                        for country, operators in product_map.items():
                            if not isinstance(operators, dict):
                                continue
                            best_op = None
                            for op_name, info in operators.items():
                                if not isinstance(info, dict):
                                    continue
                                count = int(info.get("count", 0))
                                cost = float(info.get("cost", 0))
                                if count <= 0 or cost <= 0:
                                    continue
                                if best_op is None or cost < best_op["raw_cost"]:
                                    best_op = {
                                        "country": country,
                                        "operator": op_name,
                                        "raw_cost": cost,
                                        "price": round(cost * PRICE_MULTIPLIER, 2),
                                        "count": count,
                                    }
                            if best_op:
                                offers.append(best_op)
        except Exception as exc:
            logger.warning("Failed to fetch 5sim prices for %s: %s", service, exc)

        offers.sort(key=lambda x: x["price"])
        self._prices_cache[service] = (now, offers)
        return offers

    async def buy_activation(self, country: str, operator: str, service: str) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        if not self.api_key or self.api_key == "YOUR_5SIM_API_KEY_HERE":
            return None, "5sim API key configure nahi hai. Admin se rabta karein."

        url = f"{FIVESIM_BASE_URL}/user/buy/activation/{country}/{operator}/{service}"
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    url,
                    headers=self._auth_headers(),
                    timeout=aiohttp.ClientTimeout(total=20),
                ) as resp:
                    text = await resp.text()
                    if resp.status == 200:
                        return await resp.json(), None
                    return None, f"5sim error ({resp.status}): {text[:120]}"
        except Exception as exc:
            return None, f"Network error: {exc}"

    async def check_order(self, order_id: int) -> Optional[Dict[str, Any]]:
        if not self.api_key:
            return None
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"{FIVESIM_BASE_URL}/user/check/{order_id}",
                    headers=self._auth_headers(),
                    timeout=aiohttp.ClientTimeout(total=15),
                ) as resp:
                    if resp.status == 200:
                        return await resp.json()
        except Exception as exc:
            logger.warning("check_order(%s) failed: %s", order_id, exc)
        return None

    async def cancel_order(self, order_id: int) -> bool:
        if not self.api_key:
            return False
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"{FIVESIM_BASE_URL}/user/cancel/{order_id}",
                    headers=self._auth_headers(),
                    timeout=aiohttp.ClientTimeout(total=15),
                ) as resp:
                    return resp.status == 200
        except Exception:
            return False

    async def finish_order(self, order_id: int) -> bool:
        if not self.api_key:
            return False
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"{FIVESIM_BASE_URL}/user/finish/{order_id}",
                    headers=self._auth_headers(),
                    timeout=aiohttp.ClientTimeout(total=15),
                ) as resp:
                    return resp.status == 200
        except Exception:
            return False

    async def get_profile(self) -> Optional[Dict[str, Any]]:
        if not self.api_key or self.api_key == "YOUR_5SIM_API_KEY_HERE":
            return None
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"{FIVESIM_BASE_URL}/user/profile",
                    headers=self._auth_headers(),
                    timeout=aiohttp.ClientTimeout(total=15),
                ) as resp:
                    if resp.status == 200:
                        return await resp.json()
        except Exception:
            return None
        return None


fivesim = FiveSimClient(FIVESIM_API_KEY)


# ==============================================================================
# KEYBOARDS & UI HELPERS
# ==============================================================================
def main_menu_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="📱 Services"),
                KeyboardButton(text="💳 TopUp"),
                KeyboardButton(text="⚙️ Settings"),
            ]
        ],
        resize_keyboard=True,
        is_persistent=True,
    )


def force_join_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📢 Join Official Channel", url=CHANNEL_URL)],
            [InlineKeyboardButton(text="✅ I Joined — Verify", callback_data="verify_join")],
        ]
    )


def build_services_keyboard(services: List[str], page: int = 0) -> InlineKeyboardMarkup:
    total_pages = max(1, (len(services) + SERVICES_PER_PAGE - 1) // SERVICES_PER_PAGE)
    page = max(0, min(page, total_pages - 1))
    start = page * SERVICES_PER_PAGE
    chunk = services[start : start + SERVICES_PER_PAGE]

    rows: List[List[InlineKeyboardButton]] = []
    for i in range(0, len(chunk), 2):
        row = []
        for svc in chunk[i : i + 2]:
            icon = SERVICE_ICONS.get(svc, "📲")
            label = f"{icon} {svc.capitalize()}"
            row.append(InlineKeyboardButton(text=label, callback_data=f"svc:{svc}:0"))
        rows.append(row)

    nav_row: List[InlineKeyboardButton] = []
    if page > 0:
        nav_row.append(InlineKeyboardButton(text="⬅️ Prev", callback_data=f"svcs:{page - 1}"))
    nav_row.append(InlineKeyboardButton(text=f"📄 {page + 1}/{total_pages}", callback_data="noop"))
    if page < total_pages - 1:
        nav_row.append(InlineKeyboardButton(text="Next ➡️", callback_data=f"svcs:{page + 1}"))
    rows.append(nav_row)

    rows.append([InlineKeyboardButton(text="🔍 Search Service", callback_data="search_service")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def build_countries_keyboard(service: str, offers: List[Dict[str, Any]], page: int = 0) -> InlineKeyboardMarkup:
    total_pages = max(1, (len(offers) + COUNTRIES_PER_PAGE - 1) // COUNTRIES_PER_PAGE)
    page = max(0, min(page, total_pages - 1))
    start = page * COUNTRIES_PER_PAGE
    chunk = offers[start : start + COUNTRIES_PER_PAGE]

    rows: List[List[InlineKeyboardButton]] = []
    for item in chunk:
        country = item["country"]
        operator = item["operator"]
        price = item["price"]
        count = item["count"]
        label = f"🌍 {country.capitalize()} ({operator}) — {price} {CURRENCY} [{count}]"
        rows.append(
            [InlineKeyboardButton(text=label, callback_data=f"buy:{service}:{country}:{operator}")]
        )

    nav_row: List[InlineKeyboardButton] = []
    if page > 0:
        nav_row.append(InlineKeyboardButton(text="⬅️ Prev", callback_data=f"svc:{service}:{page - 1}"))
    nav_row.append(InlineKeyboardButton(text=f"📄 {page + 1}/{total_pages}", callback_data="noop"))
    if page < total_pages - 1:
        nav_row.append(InlineKeyboardButton(text="Next ➡️", callback_data=f"svc:{service}:{page + 1}"))
    rows.append(nav_row)

    rows.append([InlineKeyboardButton(text="🔙 All Services", callback_data="svcs:0")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def order_action_keyboard(order_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🔄 Check OTP", callback_data=f"chk:{order_id}"),
                InlineKeyboardButton(text="❌ Cancel & Refund", callback_data=f"can:{order_id}"),
            ]
        ]
    )


# ==============================================================================
# FORCE-JOIN CHECK
# ==============================================================================
async def is_user_joined(bot: Bot, user_id: int) -> bool:
    if not FORCE_CHANNEL:
        return True
    try:
        member = await bot.get_chat_member(chat_id=FORCE_CHANNEL, user_id=user_id)
        return member.status in {
            ChatMemberStatus.MEMBER,
            ChatMemberStatus.ADMINISTRATOR,
            ChatMemberStatus.CREATOR,
        }
    except (TelegramBadRequest, TelegramForbiddenError) as exc:
        logger.error(
            "Force-join check failed for %s in %s: %s (Make sure bot is Admin in channel!)",
            user_id,
            FORCE_CHANNEL,
            exc,
        )
        return False


async def require_channel_join(target: Message | CallbackQuery, bot: Bot) -> bool:
    user = target.from_user
    if not user:
        return False
    if await is_user_joined(bot, user.id):
        return True

    text = (
        "🔒 <b>Channel Join Required — OTP KING</b>\n\n"
        f"Bot start karne ke liye pehle hamara official channel join karna lazmi hai:\n"
        f"📢 {FORCE_CHANNEL}\n\n"
        "Join karne ke baad neeche <b>✅ I Joined — Verify</b> button par click karein."
    )
    if isinstance(target, Message):
        await target.answer(text, reply_markup=force_join_keyboard())
    else:
        await target.answer("❌ Pehle channel join karein!", show_alert=True)
        if target.message:
            try:
                await target.message.edit_text(text, reply_markup=force_join_keyboard())
            except TelegramBadRequest:
                await target.message.answer(text, reply_markup=force_join_keyboard())
    return False


# ==============================================================================
# BACKGROUND OTP POLLING
# ==============================================================================
async def poll_order_otp(bot: Bot, chat_id: int, order_id: int) -> None:
    """Polls 5sim every 5s for up to 15 minutes for incoming SMS OTP."""
    for _ in range(180):
        await asyncio.sleep(5)
        rec = get_order_record(order_id)
        if not rec or rec["status"] != "PENDING":
            return

        data = await fivesim.check_order(order_id)
        if not data:
            continue

        status = str(data.get("status", "")).upper()
        sms_list = data.get("sms") or []

        if sms_list:
            latest = sms_list[-1]
            code = latest.get("code") or latest.get("text") or "N/A"
            full_text = latest.get("text") or code
            update_order_status(order_id, "RECEIVED", str(code))
            await fivesim.finish_order(order_id)
            try:
                await bot.send_message(
                    chat_id,
                    f"🎉 <b>OTP Received!</b>\n\n"
                    f"📱 Number: <code>{rec['phone']}</code>\n"
                    f"📲 Service: <b>{rec['service'].capitalize()}</b>\n"
                    f"🔑 Code: <code>{code}</code>\n"
                    f"💬 SMS: <i>{full_text}</i>",
                )
            except Exception as exc:
                logger.warning("Failed sending OTP to %s: %s", chat_id, exc)
            return

        if status in {"CANCELED", "TIMEOUT", "BANNED"}:
            refunded, amount = refund_order_once(order_id, status)
            if refunded:
                try:
                    await bot.send_message(
                        chat_id,
                        f"⏱ <b>Order #{order_id} {status}</b>\n\n"
                        f"OTP receive nahi hua. Aapke wallet mai <b>{amount} {CURRENCY}</b> auto-refund kar diye gaye hain.",
                    )
                except Exception:
                    pass
            return


# ==============================================================================
# FSM STATES
# ==============================================================================
class SearchState(StatesGroup):
    waiting_for_query = State()


# ==============================================================================
# ROUTER & HANDLERS
# ==============================================================================
router = Router()


async def send_welcome_and_services(message: Message, user_id: int, full_name: str, username: Optional[str]) -> None:
    upsert_user(user_id, username, full_name)
    bal = get_balance(user_id)
    services = await fivesim.get_all_services()

    await message.answer(
        f"👑 <b>Welcome to OTP KING, {html.escape(full_name)}!</b>\n"
        f"💰 Balance: <b>{bal:.2f} {CURRENCY}</b>\n\n"
        "Neeche menu se <b>Services</b>, <b>TopUp</b>, ya <b>Settings</b> select karein.",
        reply_markup=main_menu_keyboard(),
    )
    await message.answer(
        f"📱 <b>All Services ({len(services)} available)</b>\n"
        "Koi bhi service select karein number lene ke liye:",
        reply_markup=build_services_keyboard(services, page=0),
    )


@router.message(CommandStart())
async def cmd_start(message: Message, bot: Bot, state: FSMContext) -> None:
    await state.clear()
    if not await require_channel_join(message, bot):
        return
    user = message.from_user
    if user:
        await send_welcome_and_services(message, user.id, user.full_name, user.username)


@router.callback_query(F.data == "verify_join")
async def cb_verify_join(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    await state.clear()
    if not await require_channel_join(callback, bot):
        return
    await callback.answer("✅ Verified! Welcome to OTP KING!", show_alert=False)
    if callback.message and callback.from_user:
        try:
            await callback.message.delete()
        except TelegramBadRequest:
            pass
        await send_welcome_and_services(
            callback.message,
            callback.from_user.id,
            callback.from_user.full_name,
            callback.from_user.username,
        )


# --- Bottom Menu: Services ---
@router.message(F.text == "📱 Services")
async def menu_services(message: Message, bot: Bot, state: FSMContext) -> None:
    await state.clear()
    if not await require_channel_join(message, bot):
        return
    services = await fivesim.get_all_services()
    await message.answer(
        f"📱 <b>All Services ({len(services)} available)</b>\n"
        "Apni required service select karein:",
        reply_markup=build_services_keyboard(services, page=0),
    )


# --- Bottom Menu: TopUp ---
@router.message(F.text == "💳 TopUp")
async def menu_topup(message: Message, bot: Bot, state: FSMContext) -> None:
    await state.clear()
    if not await require_channel_join(message, bot):
        return
    user = message.from_user
    if not user:
        return
    upsert_user(user.id, user.username, user.full_name)
    bal = get_balance(user.id)

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="📩 Contact Admin to TopUp",
                    url=f"https://t.me/{SUPPORT_USERNAME.lstrip('@')}",
                )
            ]
        ]
    )
    await message.answer(
        "💳 <b>TopUp Wallet — OTP KING</b>\n\n"
        f"👤 Your User ID: <code>{user.id}</code>\n"
        f"💰 Current Balance: <b>{bal:.2f} {CURRENCY}</b>\n\n"
        "📌 <b>Deposit Method:</b>\n"
        "• JazzCash / EasyPaisa / Bank / USDT\n"
        f"• Payment screenshot aur apna User ID (<code>{user.id}</code>) admin ({SUPPORT_USERNAME}) ko bhejein.\n\n"
        "⚡ Balance foran aapke account mai add kar diya jayega!",
        reply_markup=kb,
    )


# --- Bottom Menu: Settings ---
@router.message(F.text == "⚙️ Settings")
async def menu_settings(message: Message, bot: Bot, state: FSMContext) -> None:
    await state.clear()
    if not await require_channel_join(message, bot):
        return
    user = message.from_user
    if not user:
        return
    upsert_user(user.id, user.username, user.full_name)
    bal = get_balance(user.id)
    orders = get_user_orders(user.id, limit=50)

    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📜 My Recent Orders", callback_data="my_orders")],
            [InlineKeyboardButton(text="📢 Official Channel", url=CHANNEL_URL)],
            [
                InlineKeyboardButton(
                    text="🆘 Support",
                    url=f"https://t.me/{SUPPORT_USERNAME.lstrip('@')}",
                )
            ],
        ]
    )
    await message.answer(
        "⚙️ <b>Settings & Profile — OTP KING</b>\n\n"
        f"👤 Name: <b>{html.escape(user.full_name)}</b>\n"
        f"🆔 User ID: <code>{user.id}</code>\n"
        f"💰 Balance: <b>{bal:.2f} {CURRENCY}</b>\n"
        f"📦 Total Orders: <b>{len(orders)}</b>\n"
        f"📢 Channel: {FORCE_CHANNEL}",
        reply_markup=kb,
    )


# --- Callbacks: Services Pagination & Search ---
@router.callback_query(F.data == "noop")
async def cb_noop(callback: CallbackQuery) -> None:
    await callback.answer()


@router.callback_query(F.data.startswith("svcs:"))
async def cb_services_page(callback: CallbackQuery, bot: Bot) -> None:
    if not await require_channel_join(callback, bot):
        return
    page = int(callback.data.split(":")[1])
    services = await fivesim.get_all_services()
    if callback.message:
        try:
            await callback.message.edit_text(
                f"📱 <b>All Services ({len(services)} available)</b>\n"
                "Apni required service select karein:",
                reply_markup=build_services_keyboard(services, page=page),
            )
        except TelegramBadRequest:
            pass
    await callback.answer()


@router.callback_query(F.data == "search_service")
async def cb_search_service(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    if not await require_channel_join(callback, bot):
        return
    await state.set_state(SearchState.waiting_for_query)
    await callback.answer()
    if callback.message:
        await callback.message.answer(
            "🔍 Service ka naam likh kar bhejein (e.g. <code>whatsapp</code>, <code>google</code>, <code>telegram</code>):"
        )


@router.message(SearchState.waiting_for_query)
async def handle_search_query(message: Message, bot: Bot, state: FSMContext) -> None:
    if not await require_channel_join(message, bot):
        return
    query = (message.text or "").strip().lower()
    await state.clear()
    services = await fivesim.get_all_services()
    matches = [s for s in services if query in s.lower()]
    if not matches:
        await message.answer(
            f"❌ <b>{html.escape(query)}</b> se koi service nahi mili. Dobara try karein ya All Services dekhein.",
            reply_markup=build_services_keyboard(services, page=0),
        )
        return
    await message.answer(
        f"🔍 <b>Search Results for '{html.escape(query)}' ({len(matches)} found):</b>",
        reply_markup=build_services_keyboard(matches, page=0),
    )


# --- Callbacks: Country Selection ---
@router.callback_query(F.data.startswith("svc:"))
async def cb_pick_service(callback: CallbackQuery, bot: Bot) -> None:
    if not await require_channel_join(callback, bot):
        return
    _, service, page_str = callback.data.split(":")
    page = int(page_str)
    await callback.answer("⏳ Loading countries & prices...")

    offers = await fivesim.get_service_offers(service)
    if not offers:
        if callback.message:
            await callback.message.edit_text(
                f"❌ <b>{service.capitalize()}</b> ke liye abhi koi number stock mai nahi hai.",
                reply_markup=InlineKeyboardMarkup(
                    inline_keyboard=[[InlineKeyboardButton(text="🔙 All Services", callback_data="svcs:0")]]
                ),
            )
        return

    if callback.message:
        try:
            await callback.message.edit_text(
                f"🌍 <b>{service.capitalize()} — Select Country</b>\n"
                f"Available countries: <b>{len(offers)}</b>\n"
                "Buy karne ke liye country par click karein:",
                reply_markup=build_countries_keyboard(service, offers, page=page),
            )
        except TelegramBadRequest:
            pass


# --- Callbacks: Buy Number ---
@router.callback_query(F.data.startswith("buy:"))
async def cb_buy_number(callback: CallbackQuery, bot: Bot) -> None:
    if not await require_channel_join(callback, bot):
        return
    user = callback.from_user
    if not user or not callback.message:
        return

    _, service, country, operator = callback.data.split(":")
    offers = await fivesim.get_service_offers(service)
    selected = next(
        (o for o in offers if o["country"] == country and o["operator"] == operator),
        None,
    )
    if not selected:
        await callback.answer("❌ Stock khatam ho gaya hai, dobara check karein.", show_alert=True)
        return

    price = float(selected["price"])
    bal = get_balance(user.id)
    if bal < price:
        await callback.answer(
            f"❌ Balance kam hai! Required: {price} {CURRENCY}, Your Balance: {bal:.2f} {CURRENCY}",
            show_alert=True,
        )
        return

    await callback.answer("⏳ Number purchase ho raha hai...")
    order_data, err = await fivesim.buy_activation(country, operator, service)
    if err or not order_data:
        await callback.message.answer(f"❌ Purchase fail ho gaya:\n<code>{html.escape(str(err))}</code>")
        return

    order_id = int(order_data["id"])
    phone = str(order_data["phone"])
    new_bal = change_balance(user.id, -price)
    create_order_record(order_id, user.id, service, country, operator, phone, price, "PENDING")

    await callback.message.answer(
        "✅ <b>Number Purchased Successfully!</b>\n\n"
        f"🆔 Order ID: <code>{order_id}</code>\n"
        f"📲 Service: <b>{service.capitalize()}</b>\n"
        f"🌍 Country: <b>{country.capitalize()}</b> ({operator})\n"
        f"📱 Phone: <code>{phone}</code>\n"
        f"💸 Cost: <b>{price} {CURRENCY}</b>\n"
        f"💰 Remaining Balance: <b>{new_bal:.2f} {CURRENCY}</b>\n\n"
        "⏳ OTP aate hi yahan auto-send ho jayega...",
        reply_markup=order_action_keyboard(order_id),
    )
    asyncio.create_task(poll_order_otp(bot, callback.message.chat.id, order_id))


# --- Callbacks: Check / Cancel Order ---
@router.callback_query(F.data.startswith("chk:"))
async def cb_check_otp(callback: CallbackQuery, bot: Bot) -> None:
    if not await require_channel_join(callback, bot):
        return
    order_id = int(callback.data.split(":")[1])
    rec = get_order_record(order_id)
    if not rec:
        await callback.answer("Order nahi mila.", show_alert=True)
        return
    if rec["status"] == "RECEIVED":
        await callback.answer(f"🔑 OTP: {rec['sms_code']}", show_alert=True)
        return

    data = await fivesim.check_order(order_id)
    if not data:
        await callback.answer("⏳ Abhi check nahi ho saka, thori dair baad try karein.", show_alert=True)
        return

    sms_list = data.get("sms") or []
    if sms_list:
        latest = sms_list[-1]
        code = latest.get("code") or latest.get("text") or "N/A"
        update_order_status(order_id, "RECEIVED", str(code))
        await fivesim.finish_order(order_id)
        await callback.answer(f"🔑 OTP: {code}", show_alert=True)
        if callback.message:
            await callback.message.answer(
                f"🎉 <b>OTP Received!</b>\n📱 <code>{rec['phone']}</code>\n🔑 Code: <code>{code}</code>"
            )
    else:
        await callback.answer("⏳ Abhi OTP nahi aaya. Wait karein...", show_alert=False)


@router.callback_query(F.data.startswith("can:"))
async def cb_cancel_order(callback: CallbackQuery, bot: Bot) -> None:
    if not await require_channel_join(callback, bot):
        return
    order_id = int(callback.data.split(":")[1])
    rec = get_order_record(order_id)
    if not rec or rec["status"] != "PENDING":
        await callback.answer("Yeh order pehle hi complete ya cancel ho chuka hai.", show_alert=True)
        return

    await fivesim.cancel_order(order_id)
    refunded, amount = refund_order_once(order_id, "CANCELED")
    if refunded:
        await callback.answer(f"✅ Canceled & {amount} {CURRENCY} refunded!", show_alert=True)
        if callback.message:
            try:
                await callback.message.edit_text(
                    f"❌ <b>Order #{order_id} Canceled</b>\n"
                    f"💰 <b>{amount} {CURRENCY}</b> aapke wallet mai refund kar diye gaye hain."
                )
            except TelegramBadRequest:
                pass
    else:
        await callback.answer("Cancel nahi ho saka.", show_alert=True)


# --- Callbacks: My Orders ---
@router.callback_query(F.data == "my_orders")
async def cb_my_orders(callback: CallbackQuery, bot: Bot) -> None:
    if not await require_channel_join(callback, bot):
        return
    if not callback.from_user or not callback.message:
        return
    orders = get_user_orders(callback.from_user.id, limit=10)
    if not orders:
        await callback.answer("Aapka abhi koi order nahi hai.", show_alert=True)
        return

    lines = ["📜 <b>Your Last 10 Orders:</b>\n"]
    for o in orders:
        otp_txt = f" | OTP: <code>{o['sms_code']}</code>" if o["sms_code"] else ""
        lines.append(
            f"• <b>#{o['order_id']}</b> {o['service'].capitalize()} ({o['country']}) — "
            f"<code>{o['phone']}</code> [{o['status']}]{otp_txt}"
        )
    await callback.answer()
    await callback.message.answer("\n".join(lines))


# ==============================================================================
# ADMIN COMMANDS
# ==============================================================================
@router.message(Command("addbal"))
async def cmd_addbal(message: Message, bot: Bot) -> None:
    if not message.from_user or message.from_user.id not in ADMIN_IDS:
        return
    parts = (message.text or "").split()
    if len(parts) != 3:
        await message.answer("Usage: <code>/addbal &lt;user_id&gt; &lt;amount&gt;</code>")
        return
    try:
        target_id = int(parts[1])
        amount = float(parts[2])
    except ValueError:
        await message.answer("❌ Invalid user_id ya amount.")
        return

    if not get_user(target_id):
        await message.answer("❌ User database mai nahi mila (pehle user bot start kare).")
        return

    new_bal = change_balance(target_id, amount)
    await message.answer(
        f"✅ User <code>{target_id}</code> ka balance update ho gaya.\n"
        f"New Balance: <b>{new_bal:.2f} {CURRENCY}</b>"
    )
    try:
        await bot.send_message(
            target_id,
            f"💰 <b>TopUp Confirmed!</b>\n"
            f"Aapke wallet mai <b>{amount:+.2f} {CURRENCY}</b> add kiye gaye hain.\n"
            f"New Balance: <b>{new_bal:.2f} {CURRENCY}</b>",
        )
    except Exception:
        pass


@router.message(Command("stats"))
async def cmd_stats(message: Message) -> None:
    if not message.from_user or message.from_user.id not in ADMIN_IDS:
        return
    users_count, orders_count = get_stats()
    profile = await fivesim.get_profile()
    fivesim_bal = f"{profile.get('balance', 'N/A')} RUB" if profile else "Not Connected"
    await message.answer(
        "📊 <b>OTP KING Admin Stats</b>\n\n"
        f"👥 Total Users: <b>{users_count}</b>\n"
        f"📦 Total Orders: <b>{orders_count}</b>\n"
        f"🔑 5sim Balance: <b>{fivesim_bal}</b>"
    )


# ==============================================================================
# ENTRYPOINT
# ==============================================================================
async def main() -> None:
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN missing in .env file!")

    init_db()
    bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=MemoryStorage())
    dp.include_router(router)

    logger.info("OTP KING Bot is starting... Force channel: %s", FORCE_CHANNEL)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
