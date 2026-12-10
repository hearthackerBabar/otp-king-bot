import asyncio
import hashlib
import hmac
import html
import json
import logging
import os
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qsl

import aiohttp
from aiohttp import web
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
    MenuButtonWebApp,
    Message,
    ReplyKeyboardMarkup,
    WebAppInfo,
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
CURRENCY = os.getenv("CURRENCY", "USD").strip()
PRICE_MULTIPLIER = float(os.getenv("PRICE_MULTIPLIER", "0.015"))
DB_PATH = os.getenv("DB_PATH", "otp_king.db").strip()
PORT = int(os.getenv("PORT", "8080"))
_railway_domain = os.getenv("RAILWAY_PUBLIC_DOMAIN", "").strip()
WEBAPP_URL = os.getenv("WEBAPP_URL", f"https://{_railway_domain}" if _railway_domain else "").strip().rstrip("/")
WEBAPP_HTML_PATH = Path(__file__).resolve().parent / "webapp.html"

FIVESIM_BASE_URL = "https://5sim.net/v1"
SERVICES_PER_PAGE = 10
COUNTRIES_PER_PAGE = 10
CACHE_TTL_SECONDS = 600  # 10 minutes cache for 5sim catalog

# Popular order matching 5sim homepage
POPULAR_SERVICES = [
    "amazon",
    "facebook",
    "telegram",
    "whatsapp",
    "google",
    "tiktok",
    "openai",
    "instagram",
    "twitter",
    "discord",
    "microsoft",
    "apple",
    "paypal",
    "uber",
    "netflix",
    "snapchat",
    "yahoo",
    "viber",
    "steam",
    "tinder",
    "linkedin",
    "airbnb",
    "ebay",
    "spotify",
]

SERVICE_DISPLAY_NAMES = {
    "amazon": "Amazon",
    "facebook": "Facebook",
    "telegram": "Telegram",
    "whatsapp": "WhatsApp",
    "google": "Google / YouTube",
    "tiktok": "TikTok / Douyin",
    "openai": "OpenAI / ChatGPT",
    "instagram": "Instagram / Threads",
    "twitter": "Twitter / X",
    "discord": "Discord",
    "microsoft": "Microsoft",
    "apple": "Apple",
    "paypal": "PayPal",
    "uber": "Uber",
    "netflix": "Netflix",
    "snapchat": "Snapchat",
    "yahoo": "Yahoo",
    "viber": "Viber",
    "steam": "Steam",
    "tinder": "Tinder",
    "linkedin": "LinkedIn",
    "airbnb": "Airbnb",
    "ebay": "eBay",
    "spotify": "Spotify",
    "wechat": "WeChat",
    "signal": "Signal",
    "line": "LINE",
    "vkontakte": "VK",
    "roblox": "Roblox",
    "binance": "Binance",
    "coinbase": "Coinbase",
    "wise": "Wise",
    "revolut": "Revolut",
    "shopee": "Shopee",
    "lazada": "Lazada",
    "aliexpress": "AliExpress",
    "temu": "Temu",
    "shein": "SHEIN",
    "claude": "Claude AI",
    "other": "Other Service",
}

SERVICE_ICONS = {
    "amazon": "📦",
    "facebook": "📘",
    "telegram": "✈️",
    "whatsapp": "🟢",
    "google": "🔍",
    "tiktok": "🎵",
    "openai": "🤖",
    "instagram": "📸",
    "twitter": "🐦",
    "discord": "🎮",
    "microsoft": "🪟",
    "apple": "🍎",
    "paypal": "💳",
    "uber": "🚗",
    "netflix": "🎬",
    "snapchat": "👻",
    "yahoo": "🟣",
    "viber": "📞",
    "steam": "🕹",
    "tinder": "🔥",
    "linkedin": "💼",
    "airbnb": "🏠",
    "ebay": "🛒",
    "spotify": "🎧",
    "wechat": "💬",
    "signal": "🔐",
    "line": "🟩",
    "vkontakte": "🔵",
    "roblox": "🧱",
    "binance": "🪙",
    "coinbase": "💰",
    "wise": "💸",
    "revolut": "🏦",
    "shopee": "🛍",
    "lazada": "🛍",
    "aliexpress": "📦",
    "temu": "🛍",
    "shein": "👗",
    "claude": "🧠",
    "gmail": "✉️",
    "youtube": "▶️",
    "reddit": "👽",
    "twitch": "📺",
    "pinterest": "📌",
    "bumble": "🐝",
    "badoo": "💜",
    "olx": "🏷",
    "fiverr": "💚",
    "upwork": "💻",
    "freelancer": "💻",
    "nike": "👟",
    "adidas": "👟",
    "foodpanda": "🐼",
    "bolt": "⚡",
    "grab": "🚕",
    "lyft": "🚖",
    "doordash": "🍔",
    "deliveroo": "🍕",
    "glovo": "🛵",
    "other": "🌐",
}

POPULAR_COUNTRIES = [
    "england",
    "usa",
    "canada",
    "indonesia",
    "philippines",
    "cambodia",
    "southafrica",
    "india",
    "pakistan",
    "germany",
    "netherlands",
    "france",
    "russia",
    "brazil",
    "vietnam",
    "malaysia",
    "thailand",
    "turkey",
    "ukraine",
    "poland",
]

COUNTRY_META: Dict[str, Tuple[str, str]] = {
    "afghanistan": ("🇦🇫", "Afghanistan"),
    "albania": ("🇦🇱", "Albania"),
    "algeria": ("🇩🇿", "Algeria"),
    "angola": ("🇦🇴", "Angola"),
    "antiguaandbarbuda": ("🇦🇬", "Antigua & Barbuda"),
    "argentina": ("🇦🇷", "Argentina"),
    "armenia": ("🇦🇲", "Armenia"),
    "aruba": ("🇦🇼", "Aruba"),
    "australia": ("🇦🇺", "Australia"),
    "austria": ("🇦🇹", "Austria"),
    "azerbaijan": ("🇦🇿", "Azerbaijan"),
    "bahamas": ("🇧🇸", "Bahamas"),
    "bahrain": ("🇧🇭", "Bahrain"),
    "bangladesh": ("🇧🇩", "Bangladesh"),
    "barbados": ("🇧🇧", "Barbados"),
    "belarus": ("🇧🇾", "Belarus"),
    "belgium": ("🇧🇪", "Belgium"),
    "belize": ("🇧🇿", "Belize"),
    "benin": ("🇧🇯", "Benin"),
    "bhutan": ("🇧🇹", "Bhutan"),
    "bih": ("🇧🇦", "Bosnia & Herzegovina"),
    "bolivia": ("🇧🇴", "Bolivia"),
    "botswana": ("🇧🇼", "Botswana"),
    "brazil": ("🇧🇷", "Brazil"),
    "brunei": ("🇧🇳", "Brunei"),
    "bulgaria": ("🇧🇬", "Bulgaria"),
    "burkinafaso": ("🇧🇫", "Burkina Faso"),
    "burundi": ("🇧🇮", "Burundi"),
    "cambodia": ("🇰🇭", "Cambodia"),
    "cameroon": ("🇨🇲", "Cameroon"),
    "canada": ("🇨🇦", "Canada"),
    "capeverde": ("🇨🇻", "Cape Verde"),
    "caymanislands": ("🇰🇾", "Cayman Islands"),
    "chad": ("🇹🇩", "Chad"),
    "chile": ("🇨🇱", "Chile"),
    "china": ("🇨🇳", "China"),
    "colombia": ("🇨🇴", "Colombia"),
    "comoros": ("🇰🇲", "Comoros"),
    "congo": ("🇨🇬", "Congo"),
    "costarica": ("🇨🇷", "Costa Rica"),
    "croatia": ("🇭🇷", "Croatia"),
    "cyprus": ("🇨🇾", "Cyprus"),
    "czech": ("🇨🇿", "Czech Republic"),
    "denmark": ("🇩🇰", "Denmark"),
    "djibouti": ("🇩🇯", "Djibouti"),
    "dominica": ("🇩🇲", "Dominica"),
    "dominicana": ("🇩🇴", "Dominican Republic"),
    "easttimor": ("🇹🇱", "East Timor"),
    "ecuador": ("🇪🇨", "Ecuador"),
    "egypt": ("🇪🇬", "Egypt"),
    "england": ("🇬🇧", "England"),
    "equatorialguinea": ("🇬🇶", "Equatorial Guinea"),
    "estonia": ("🇪🇪", "Estonia"),
    "ethiopia": ("🇪🇹", "Ethiopia"),
    "finland": ("🇫🇮", "Finland"),
    "france": ("🇫🇷", "France"),
    "frenchguiana": ("🇬🇫", "French Guiana"),
    "gabon": ("🇬🇦", "Gabon"),
    "gambia": ("🇬🇲", "Gambia"),
    "georgia": ("🇬🇪", "Georgia"),
    "germany": ("🇩🇪", "Germany"),
    "ghana": ("🇬🇭", "Ghana"),
    "gibraltar": ("🇬🇮", "Gibraltar"),
    "greece": ("🇬🇷", "Greece"),
    "grenada": ("🇬🇩", "Grenada"),
    "guadeloupe": ("🇬🇵", "Guadeloupe"),
    "guatemala": ("🇬🇹", "Guatemala"),
    "guinea": ("🇬🇳", "Guinea"),
    "guineabissau": ("🇬🇼", "Guinea-Bissau"),
    "guyana": ("🇬🇾", "Guyana"),
    "haiti": ("🇭🇹", "Haiti"),
    "honduras": ("🇭🇳", "Honduras"),
    "hongkong": ("🇭🇰", "Hong Kong"),
    "hungary": ("🇭🇺", "Hungary"),
    "iceland": ("🇮🇸", "Iceland"),
    "india": ("🇮🇳", "India"),
    "indonesia": ("🇮🇩", "Indonesia"),
    "iran": ("🇮🇷", "Iran"),
    "iraq": ("🇮🇶", "Iraq"),
    "ireland": ("🇮🇪", "Ireland"),
    "israel": ("🇮🇱", "Israel"),
    "italy": ("🇮🇹", "Italy"),
    "ivorycoast": ("🇨🇮", "Ivory Coast"),
    "jamaica": ("🇯🇲", "Jamaica"),
    "japan": ("🇯🇵", "Japan"),
    "jordan": ("🇯🇴", "Jordan"),
    "kazakhstan": ("🇰🇿", "Kazakhstan"),
    "kenya": ("🇰🇪", "Kenya"),
    "kuwait": ("🇰🇼", "Kuwait"),
    "kyrgyzstan": ("🇰🇬", "Kyrgyzstan"),
    "laos": ("🇱🇦", "Laos"),
    "latvia": ("🇱🇻", "Latvia"),
    "lebanon": ("🇱🇧", "Lebanon"),
    "lesotho": ("🇱🇸", "Lesotho"),
    "liberia": ("🇱🇷", "Liberia"),
    "libya": ("🇱🇾", "Libya"),
    "lithuania": ("🇱🇹", "Lithuania"),
    "luxembourg": ("🇱🇺", "Luxembourg"),
    "macau": ("🇲🇴", "Macau"),
    "madagascar": ("🇲🇬", "Madagascar"),
    "malawi": ("🇲🇼", "Malawi"),
    "malaysia": ("🇲🇾", "Malaysia"),
    "maldives": ("🇲🇻", "Maldives"),
    "mali": ("🇲🇱", "Mali"),
    "malta": ("🇲🇹", "Malta"),
    "mauritania": ("🇲🇷", "Mauritania"),
    "mauritius": ("🇲🇺", "Mauritius"),
    "mexico": ("🇲🇽", "Mexico"),
    "moldova": ("🇲🇩", "Moldova"),
    "monaco": ("🇲🇨", "Monaco"),
    "mongolia": ("🇲🇳", "Mongolia"),
    "montenegro": ("🇲🇪", "Montenegro"),
    "montserrat": ("🇲🇸", "Montserrat"),
    "morocco": ("🇲🇦", "Morocco"),
    "mozambique": ("🇲🇿", "Mozambique"),
    "myanmar": ("🇲🇲", "Myanmar"),
    "namibia": ("🇳🇦", "Namibia"),
    "nepal": ("🇳🇵", "Nepal"),
    "netherlands": ("🇳🇱", "Netherlands"),
    "newcaledonia": ("🇳🇨", "New Caledonia"),
    "newzealand": ("🇳🇿", "New Zealand"),
    "nicaragua": ("🇳🇮", "Nicaragua"),
    "niger": ("🇳🇪", "Niger"),
    "nigeria": ("🇳🇬", "Nigeria"),
    "northmacedonia": ("🇲🇰", "North Macedonia"),
    "norway": ("🇳🇴", "Norway"),
    "oman": ("🇴🇲", "Oman"),
    "pakistan": ("🇵🇰", "Pakistan"),
    "palestine": ("🇵🇸", "Palestine"),
    "panama": ("🇵🇦", "Panama"),
    "papuanewguinea": ("🇵🇬", "Papua New Guinea"),
    "paraguay": ("🇵🇾", "Paraguay"),
    "peru": ("🇵🇪", "Peru"),
    "philippines": ("🇵🇭", "Philippines"),
    "poland": ("🇵🇱", "Poland"),
    "portugal": ("🇵🇹", "Portugal"),
    "puertorico": ("🇵🇷", "Puerto Rico"),
    "qatar": ("🇶🇦", "Qatar"),
    "reunion": ("🇷🇪", "Reunion"),
    "romania": ("🇷🇴", "Romania"),
    "russia": ("🇷🇺", "Russia"),
    "rwanda": ("🇷🇼", "Rwanda"),
    "saintkittsandnevis": ("🇰🇳", "Saint Kitts & Nevis"),
    "saintlucia": ("🇱🇨", "Saint Lucia"),
    "saintvincentandgrenadines": ("🇻🇨", "Saint Vincent"),
    "salvador": ("🇸🇻", "El Salvador"),
    "samoa": ("🇼🇸", "Samoa"),
    "saotomeandprincipe": ("🇸🇹", "Sao Tome"),
    "saudiarabia": ("🇸🇦", "Saudi Arabia"),
    "senegal": ("🇸🇳", "Senegal"),
    "serbia": ("🇷🇸", "Serbia"),
    "seychelles": ("🇸🇨", "Seychelles"),
    "sierraleone": ("🇸🇱", "Sierra Leone"),
    "singapore": ("🇸🇬", "Singapore"),
    "slovakia": ("🇸🇰", "Slovakia"),
    "slovenia": ("🇸🇮", "Slovenia"),
    "solomonislands": ("🇸🇧", "Solomon Islands"),
    "somalia": ("🇸🇴", "Somalia"),
    "southafrica": ("🇿🇦", "South Africa"),
    "southkorea": ("🇰🇷", "South Korea"),
    "southsudan": ("🇸🇸", "South Sudan"),
    "spain": ("🇪🇸", "Spain"),
    "srilanka": ("🇱🇰", "Sri Lanka"),
    "sudan": ("🇸🇩", "Sudan"),
    "suriname": ("🇸🇷", "Suriname"),
    "swaziland": ("🇸🇿", "Eswatini"),
    "sweden": ("🇸🇪", "Sweden"),
    "switzerland": ("🇨🇭", "Switzerland"),
    "syria": ("🇸🇾", "Syria"),
    "taiwan": ("🇹🇼", "Taiwan"),
    "tajikistan": ("🇹🇯", "Tajikistan"),
    "tanzania": ("🇹🇿", "Tanzania"),
    "thailand": ("🇹🇭", "Thailand"),
    "togo": ("🇹🇬", "Togo"),
    "tonga": ("🇹🇴", "Tonga"),
    "trinidadandtobago": ("🇹🇹", "Trinidad & Tobago"),
    "tunisia": ("🇹🇳", "Tunisia"),
    "turkey": ("🇹🇷", "Turkey"),
    "turkmenistan": ("🇹🇲", "Turkmenistan"),
    "uganda": ("🇺🇬", "Uganda"),
    "ukraine": ("🇺🇦", "Ukraine"),
    "uae": ("🇦🇪", "UAE"),
    "unitedarabemirates": ("🇦🇪", "UAE"),
    "uruguay": ("🇺🇾", "Uruguay"),
    "usa": ("🇺🇸", "USA"),
    "uzbekistan": ("🇺🇿", "Uzbekistan"),
    "venezuela": ("🇻🇪", "Venezuela"),
    "vietnam": ("🇻🇳", "Vietnam"),
    "yemen": ("🇾🇪", "Yemen"),
    "zambia": ("🇿🇲", "Zambia"),
    "zimbabwe": ("🇿🇼", "Zimbabwe"),
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("otp_king")


# ==============================================================================
# FORMATTING HELPERS
# ==============================================================================
def format_price(amount: float) -> str:
    if CURRENCY.upper() == "USD":
        return f"${amount:.2f}"
    return f"{amount:.2f} {CURRENCY}"


def format_qty(qty: int) -> str:
    if qty >= 1_000_000:
        return f"{qty / 1_000_000:.1f}M"
    if qty >= 1_000:
        return f"{qty / 1_000:.1f}K"
    return str(qty)


def service_icon(slug: str) -> str:
    return SERVICE_ICONS.get(slug.lower(), "📱")


def service_label(slug: str) -> str:
    return SERVICE_DISPLAY_NAMES.get(slug.lower(), slug.capitalize())


def country_flag_and_name(slug: str) -> Tuple[str, str]:
    key = slug.lower().replace(" ", "").replace("_", "").replace("-", "")
    if key in COUNTRY_META:
        return COUNTRY_META[key]
    return "🏳️", slug.capitalize()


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
        self._services_cache: List[Dict[str, Any]] = []
        self._services_cache_ts: float = 0.0
        self._prices_cache: Dict[str, Tuple[float, List[Dict[str, Any]]]] = {}

    def _auth_headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
        }

    async def get_all_services(self) -> List[Dict[str, Any]]:
        """Returns list of dicts: {slug, name, icon, price, qty} ordered like 5sim."""
        now = time.time()
        if self._services_cache and (now - self._services_cache_ts) < CACHE_TTL_SECONDS:
            return self._services_cache

        catalog: Dict[str, Dict[str, Any]] = {}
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
                            for slug, info in data.items():
                                if not isinstance(info, dict):
                                    continue
                                qty = int(info.get("Qty", 0) or 0)
                                raw_price = float(info.get("Price", 0) or 0)
                                if qty <= 0:
                                    continue
                                catalog[slug] = {
                                    "slug": slug,
                                    "name": service_label(slug),
                                    "icon": service_icon(slug),
                                    "price": round(raw_price * PRICE_MULTIPLIER, 2) if raw_price > 0 else 0.0,
                                    "qty": qty,
                                }
        except Exception as exc:
            logger.warning("Failed to fetch 5sim services: %s", exc)

        if not catalog:
            for slug in POPULAR_SERVICES:
                catalog[slug] = {
                    "slug": slug,
                    "name": service_label(slug),
                    "icon": service_icon(slug),
                    "price": 0.0,
                    "qty": 0,
                }

        popular_list = [catalog[s] for s in POPULAR_SERVICES if s in catalog]
        popular_set = {s["slug"] for s in popular_list}
        others = sorted(
            [v for k, v in catalog.items() if k not in popular_set],
            key=lambda x: (-x["qty"], x["name"]),
        )
        ordered = popular_list + others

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
                        # 5sim returns: { product: { country: { operator: { cost, count, rate } } } }
                        product_map = {}
                        if isinstance(data, dict):
                            if service in data and isinstance(data[service], dict):
                                product_map = data[service]
                            elif len(data) == 1:
                                only_val = next(iter(data.values()))
                                if isinstance(only_val, dict):
                                    product_map = only_val

                        for country, operators in product_map.items():
                            if not isinstance(operators, dict):
                                continue
                            best_op = None
                            total_count = 0
                            for op_name, info in operators.items():
                                if not isinstance(info, dict):
                                    continue
                                count = int(info.get("count", 0) or 0)
                                cost = float(info.get("cost", 0) or 0)
                                if count <= 0 or cost <= 0:
                                    continue
                                total_count += count
                                if best_op is None or cost < best_op["raw_cost"]:
                                    flag, cname = country_flag_and_name(country)
                                    best_op = {
                                        "country": country,
                                        "country_name": cname,
                                        "flag": flag,
                                        "operator": op_name,
                                        "raw_cost": cost,
                                        "price": round(cost * PRICE_MULTIPLIER, 2),
                                        "count": count,
                                    }
                            if best_op:
                                best_op["total_count"] = total_count
                                offers.append(best_op)
        except Exception as exc:
            logger.warning("Failed to fetch 5sim prices for %s: %s", service, exc)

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
# KEYBOARDS & UI HELPERS (5sim-style)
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


def build_services_keyboard(services: List[Dict[str, Any]], page: int = 0) -> InlineKeyboardMarkup:
    total_pages = max(1, (len(services) + SERVICES_PER_PAGE - 1) // SERVICES_PER_PAGE)
    page = max(0, min(page, total_pages - 1))
    start = page * SERVICES_PER_PAGE
    chunk = services[start : start + SERVICES_PER_PAGE]

    rows: List[List[InlineKeyboardButton]] = []
    if WEBAPP_URL:
        rows.append([
            InlineKeyboardButton(
                text="🚀 Open OTP KING Mini App (5sim UI)",
                web_app=WebAppInfo(url=WEBAPP_URL),
            )
        ])
    rows.append([InlineKeyboardButton(text="🔍 Find website or app", callback_data="search_service")])

    for item in chunk:
        icon = item["icon"]
        name = item["name"]
        price_str = f"from {format_price(item['price'])}" if item["price"] > 0 else ""
        qty_str = f"({format_qty(item['qty'])})" if item["qty"] > 0 else ""
        parts = [p for p in [price_str, qty_str] if p]
        suffix = f"  •  {' '.join(parts)}" if parts else ""
        label = f"{icon} {name}{suffix}"
        rows.append([InlineKeyboardButton(text=label, callback_data=f"svc:{item['slug']}:pop:0")])

    nav_row: List[InlineKeyboardButton] = []
    if page > 0:
        nav_row.append(InlineKeyboardButton(text="⬅️ Prev", callback_data=f"svcs:{page - 1}"))
    nav_row.append(InlineKeyboardButton(text=f"📄 {page + 1}/{total_pages}", callback_data="noop"))
    if page < total_pages - 1:
        nav_row.append(InlineKeyboardButton(text="Next ➡️", callback_data=f"svcs:{page + 1}"))
    rows.append(nav_row)

    return InlineKeyboardMarkup(inline_keyboard=rows)


def sort_offers(offers: List[Dict[str, Any]], sort_mode: str) -> List[Dict[str, Any]]:
    if sort_mode == "cheap":
        return sorted(offers, key=lambda x: (x["price"], -x.get("total_count", x["count"])))
    # Default "pop": popular 5sim countries first, then cheapest
    pop_rank = {c: idx for idx, c in enumerate(POPULAR_COUNTRIES)}
    return sorted(
        offers,
        key=lambda x: (
            0 if x["country"] in pop_rank else 1,
            pop_rank.get(x["country"], 999),
            x["price"],
        ),
    )


def build_countries_keyboard(
    service: str,
    offers: List[Dict[str, Any]],
    sort_mode: str = "pop",
    page: int = 0,
) -> InlineKeyboardMarkup:
    ordered = sort_offers(offers, sort_mode)
    total_pages = max(1, (len(ordered) + COUNTRIES_PER_PAGE - 1) // COUNTRIES_PER_PAGE)
    page = max(0, min(page, total_pages - 1))
    start = page * COUNTRIES_PER_PAGE
    chunk = ordered[start : start + COUNTRIES_PER_PAGE]

    rows: List[List[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(text="🔍 Find country", callback_data=f"search_country:{service}"),
            InlineKeyboardButton(
                text="💰 Sort: Cheapest" if sort_mode == "pop" else "⭐ Sort: Popular",
                callback_data=f"svc:{service}:{'cheap' if sort_mode == 'pop' else 'pop'}:0",
            ),
        ]
    ]

    for item in chunk:
        flag = item["flag"]
        cname = item["country_name"]
        price_str = format_price(item["price"])
        qty_str = format_qty(item.get("total_count", item["count"]))
        label = f"{flag} {cname}  •  {price_str}  ({qty_str})"
        rows.append(
            [
                InlineKeyboardButton(
                    text=label,
                    callback_data=f"buy:{service}:{item['country']}:{item['operator']}",
                )
            ]
        )

    nav_row: List[InlineKeyboardButton] = []
    if page > 0:
        nav_row.append(InlineKeyboardButton(text="⬅️ Prev", callback_data=f"svc:{service}:{sort_mode}:{page - 1}"))
    nav_row.append(InlineKeyboardButton(text=f"📄 {page + 1}/{total_pages}", callback_data="noop"))
    if page < total_pages - 1:
        nav_row.append(InlineKeyboardButton(text="Next ➡️", callback_data=f"svc:{service}:{sort_mode}:{page + 1}"))
    rows.append(nav_row)

    rows.append([InlineKeyboardButton(text="🔙 1. Back to Services", callback_data="svcs:0")])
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
        if member.status in {
            ChatMemberStatus.MEMBER,
            ChatMemberStatus.ADMINISTRATOR,
            ChatMemberStatus.CREATOR,
        }:
            return True
        if member.status == ChatMemberStatus.RESTRICTED and getattr(member, "is_member", False):
            return True
        return False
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
                    f"📲 Service: <b>{service_label(rec['service'])}</b>\n"
                    f"🔑 Code: <code>{code}</code>\n"
                    f"💬 SMS: <i>{html.escape(str(full_text))}</i>",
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
                        f"OTP receive nahi hua. Aapke wallet mai <b>{format_price(amount)}</b> auto-refund kar diye gaye hain.",
                    )
                except Exception:
                    pass
            return


# ==============================================================================
# FSM STATES
# ==============================================================================
class SearchState(StatesGroup):
    waiting_for_service = State()
    waiting_for_country = State()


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
        f"💰 Balance: <b>{format_price(bal)}</b>\n\n"
        "Neeche menu se <b>Services</b>, <b>TopUp</b>, ya <b>Settings</b> select karein.",
        reply_markup=main_menu_keyboard(),
    )
    await message.answer(
        f"<b>1. Select service</b> ({len(services)} available)\n"
        "Kisi bhi service par click karein, phir country select karein:",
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
        f"<b>1. Select service</b> ({len(services)} available)\n"
        "Kisi bhi service par click karein, phir country select karein:",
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
        f"💰 Current Balance: <b>{format_price(bal)}</b>\n\n"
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
        f"💰 Balance: <b>{format_price(bal)}</b>\n"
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
                f"<b>1. Select service</b> ({len(services)} available)\n"
                "Kisi bhi service par click karein, phir country select karein:",
                reply_markup=build_services_keyboard(services, page=page),
            )
        except TelegramBadRequest:
            pass
    await callback.answer()


@router.callback_query(F.data == "search_service")
async def cb_search_service(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    if not await require_channel_join(callback, bot):
        return
    await state.set_state(SearchState.waiting_for_service)
    await callback.answer()
    if callback.message:
        await callback.message.answer(
            "🔍 Website ya app ka naam likh kar bhejein (e.g. <code>whatsapp</code>, <code>google</code>, <code>openai</code>):"
        )


@router.message(SearchState.waiting_for_service)
async def handle_search_service(message: Message, bot: Bot, state: FSMContext) -> None:
    if not await require_channel_join(message, bot):
        return
    query = (message.text or "").strip().lower()
    await state.clear()
    services = await fivesim.get_all_services()
    matches = [
        s for s in services
        if query in s["slug"].lower() or query in s["name"].lower()
    ]
    if not matches:
        await message.answer(
            f"❌ <b>{html.escape(query)}</b> se koi service nahi mili. All Services neeche hain:",
            reply_markup=build_services_keyboard(services, page=0),
        )
        return
    await message.answer(
        f"🔍 <b>Search Results for '{html.escape(query)}' ({len(matches)} found):</b>",
        reply_markup=build_services_keyboard(matches, page=0),
    )


# --- Callbacks: 2. Select Country & Search Country ---
@router.callback_query(F.data.startswith("svc:"))
async def cb_pick_service(callback: CallbackQuery, bot: Bot) -> None:
    if not await require_channel_join(callback, bot):
        return
    parts = callback.data.split(":")
    service = parts[1]
    if len(parts) == 4:
        sort_mode = parts[2]
        page = int(parts[3])
    else:
        sort_mode = "pop"
        page = int(parts[2])

    await callback.answer("⏳ Loading countries...")

    offers = await fivesim.get_service_offers(service)
    icon = service_icon(service)
    sname = service_label(service)

    if not offers:
        if callback.message:
            try:
                await callback.message.edit_text(
                    f"❌ {icon} <b>{sname}</b> ke liye abhi koi number stock mai nahi hai.",
                    reply_markup=InlineKeyboardMarkup(
                        inline_keyboard=[[InlineKeyboardButton(text="🔙 1. Back to Services", callback_data="svcs:0")]]
                    ),
                )
            except TelegramBadRequest:
                pass
        return

    sort_label = "Popular" if sort_mode == "pop" else "Cheapest"
    if callback.message:
        try:
            await callback.message.edit_text(
                f"{icon} <b>{sname}</b>\n"
                f"<b>2. Select country</b> ({len(offers)} available • Sorted by {sort_label})\n"
                "Buy karne ke liye country par click karein:",
                reply_markup=build_countries_keyboard(service, offers, sort_mode=sort_mode, page=page),
            )
        except TelegramBadRequest:
            pass


@router.callback_query(F.data.startswith("search_country:"))
async def cb_search_country(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    if not await require_channel_join(callback, bot):
        return
    service = callback.data.split(":")[1]
    await state.set_state(SearchState.waiting_for_country)
    await state.update_data(service=service)
    await callback.answer()
    if callback.message:
        await callback.message.answer(
            f"🔍 <b>{service_label(service)}</b> ke liye country ka naam likhein "
            "(e.g. <code>usa</code>, <code>england</code>, <code>pakistan</code>, <code>india</code>):"
        )


@router.message(SearchState.waiting_for_country)
async def handle_search_country(message: Message, bot: Bot, state: FSMContext) -> None:
    if not await require_channel_join(message, bot):
        return
    data = await state.get_data()
    service = data.get("service", "")
    query = (message.text or "").strip().lower()
    await state.clear()

    if not service:
        return

    offers = await fivesim.get_service_offers(service)
    matches = [
        o for o in offers
        if query in o["country"].lower() or query in o["country_name"].lower()
    ]
    icon = service_icon(service)
    sname = service_label(service)

    if not matches:
        await message.answer(
            f"❌ {icon} <b>{sname}</b> mai <b>{html.escape(query)}</b> nahi mili. Available countries:",
            reply_markup=build_countries_keyboard(service, offers, sort_mode="pop", page=0),
        )
        return

    await message.answer(
        f"🔍 {icon} <b>{sname}</b> — Country results for '{html.escape(query)}' ({len(matches)} found):",
        reply_markup=build_countries_keyboard(service, matches, sort_mode="pop", page=0),
    )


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
            f"❌ Balance kam hai! Required: {format_price(price)}, Your Balance: {format_price(bal)}",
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

    flag, cname = country_flag_and_name(country)
    await callback.message.answer(
        "✅ <b>Number Purchased Successfully!</b>\n\n"
        f"🆔 Order ID: <code>{order_id}</code>\n"
        f"{service_icon(service)} Service: <b>{service_label(service)}</b>\n"
        f"{flag} Country: <b>{cname}</b> ({operator})\n"
        f"📱 Phone: <code>{phone}</code>\n"
        f"💸 Cost: <b>{format_price(price)}</b>\n"
        f"💰 Remaining Balance: <b>{format_price(new_bal)}</b>\n\n"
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
        await callback.answer(f"✅ Canceled & {format_price(amount)} refunded!", show_alert=True)
        if callback.message:
            try:
                await callback.message.edit_text(
                    f"❌ <b>Order #{order_id} Canceled</b>\n"
                    f"💰 <b>{format_price(amount)}</b> aapke wallet mai refund kar diye gaye hain."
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
        flag, cname = country_flag_and_name(o["country"])
        otp_txt = f" | OTP: <code>{o['sms_code']}</code>" if o["sms_code"] else ""
        lines.append(
            f"• <b>#{o['order_id']}</b> {service_icon(o['service'])} {service_label(o['service'])} ({flag} {cname}) — "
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
        f"New Balance: <b>{format_price(new_bal)}</b>"
    )
    try:
        await bot.send_message(
            target_id,
            f"💰 <b>TopUp Confirmed!</b>\n"
            f"Aapke wallet mai <b>{amount:+.2f} {CURRENCY}</b> add kiye gaye hain.\n"
            f"New Balance: <b>{format_price(new_bal)}</b>",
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
# CDN ICON & MINI APP API SERVER
# ==============================================================================
SIMPLE_ICON_SLUGS = {
    "twitter": "x",
    "vkontakte": "vk",
    "microsoft": "microsoft",
    "amazon": "amazon",
    "openai": "openai",
    "google": "google",
    "facebook": "facebook",
    "instagram": "instagram",
    "whatsapp": "whatsapp",
    "telegram": "telegram",
    "tiktok": "tiktok",
    "discord": "discord",
    "apple": "apple",
    "paypal": "paypal",
    "uber": "uber",
    "netflix": "netflix",
    "snapchat": "snapchat",
    "yahoo": "yahoo",
    "viber": "viber",
    "steam": "steam",
    "tinder": "tinder",
    "linkedin": "linkedin",
    "airbnb": "airbnb",
    "ebay": "ebay",
    "spotify": "spotify",
    "wechat": "wechat",
    "signal": "signal",
    "line": "line",
    "roblox": "roblox",
    "binance": "binance",
    "coinbase": "coinbase",
    "wise": "wise",
    "revolut": "revolut",
    "shopee": "shopee",
    "aliexpress": "aliexpress",
    "reddit": "reddit",
    "twitch": "twitch",
    "pinterest": "pinterest",
    "fiverr": "fiverr",
    "upwork": "upwork",
    "nike": "nike",
    "adidas": "adidas",
    "foodpanda": "foodpanda",
    "bolt": "bolt",
    "grab": "grab",
    "lyft": "lyft",
    "doordash": "doordash",
    "deliveroo": "deliveroo",
    "claude": "anthropic",
}


def service_cdn_urls(slug: str) -> Tuple[str, str]:
    clean = slug.lower().strip()
    si_slug = SIMPLE_ICON_SLUGS.get(clean, clean)
    primary = f"https://cdn.simpleicons.org/{si_slug}"
    fallback = f"https://www.google.com/s2/favicons?domain={clean}.com&sz=64"
    return primary, fallback


def flag_emoji_to_cdn_url(flag_emoji: str) -> str:
    """Converts regional indicator flag emoji (e.g. 🇺🇸) to FlagCDN URL."""
    chars = [ord(ch) - 0x1F1E6 + ord("a") for ch in flag_emoji if 0x1F1E6 <= ord(ch) <= 0x1F1FF]
    if len(chars) == 2:
        iso2 = "".join(chr(c) for c in chars)
        return f"https://flagcdn.com/w40/{iso2}.png"
    return ""


def verify_telegram_init_data(init_data: str) -> Optional[Dict[str, Any]]:
    """Verifies Telegram WebApp initData HMAC-SHA256 signature and returns user dict."""
    if not init_data or not BOT_TOKEN:
        return None
    try:
        parsed = dict(parse_qsl(init_data, keep_blank_values=True))
        received_hash = parsed.pop("hash", "")
        if not received_hash:
            return None
        data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(parsed.items()))
        secret_key = hmac.new(b"WebAppData", BOT_TOKEN.encode("utf-8"), hashlib.sha256).digest()
        calc_hash = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calc_hash, received_hash):
            return None
        user_raw = parsed.get("user")
        return json.loads(user_raw) if user_raw else None
    except Exception:
        return None


def create_web_app(bot: Bot) -> web.Application:
    app = web.Application()

    async def get_authed_user(request: web.Request) -> Tuple[Optional[Dict[str, Any]], Optional[web.Response]]:
        init_data = request.headers.get("X-Telegram-Init-Data", "")
        tg_user = verify_telegram_init_data(init_data)
        if not tg_user or "id" not in tg_user:
            return None, web.json_response({"ok": False, "error": "Please open this app inside Telegram bot."}, status=401)
        uid = int(tg_user["id"])
        if not await is_user_joined(bot, uid):
            return None, web.json_response({"ok": False, "error": "not_joined", "channel_url": CHANNEL_URL}, status=403)
        full_name = " ".join(filter(None, [tg_user.get("first_name", ""), tg_user.get("last_name", "")])).strip() or "User"
        upsert_user(uid, tg_user.get("username", ""), full_name)
        return {"id": uid, "full_name": full_name, "username": tg_user.get("username", "")}, None

    async def handle_index(_request: web.Request) -> web.Response:
        if WEBAPP_HTML_PATH.exists():
            return web.FileResponse(WEBAPP_HTML_PATH)
        return web.Response(text="OTP KING Mini App HTML not found.", status=404)

    async def handle_me(request: web.Request) -> web.Response:
        user, err_resp = await get_authed_user(request)
        if err_resp:
            return err_resp
        bal = get_balance(user["id"])
        return web.json_response({
            "ok": True,
            "user_id": user["id"],
            "full_name": user["full_name"],
            "balance": bal,
            "balance_formatted": format_price(bal),
            "currency": CURRENCY,
            "support_url": f"https://t.me/{SUPPORT_USERNAME.lstrip('@')}",
        })

    async def handle_services(request: web.Request) -> web.Response:
        _, err_resp = await get_authed_user(request)
        if err_resp:
            return err_resp
        services = await fivesim.get_all_services()
        payload = []
        for s in services:
            icon_url, fallback_url = service_cdn_urls(s["slug"])
            payload.append({
                "slug": s["slug"],
                "name": s["name"],
                "icon": s["icon"],
                "icon_url": icon_url,
                "fallback_icon_url": fallback_url,
                "price": s["price"],
                "price_formatted": format_price(s["price"]),
                "qty": s["qty"],
            })
        return web.json_response({"ok": True, "services": payload})

    async def handle_countries(request: web.Request) -> web.Response:
        _, err_resp = await get_authed_user(request)
        if err_resp:
            return err_resp
        service = request.query.get("service", "").strip().lower()
        sort_mode = request.query.get("sort", "pop").strip().lower()
        if not service:
            return web.json_response({"ok": False, "error": "service required"}, status=400)
        offers = sort_offers(await fivesim.get_service_offers(service), sort_mode)
        payload = []
        for o in offers:
            payload.append({
                "country": o["country"],
                "country_name": o["country_name"],
                "flag": o["flag"],
                "flag_url": flag_emoji_to_cdn_url(o["flag"]),
                "operator": o["operator"],
                "price": o["price"],
                "price_formatted": format_price(o["price"]),
                "count": o["count"],
                "total_count": o.get("total_count", o["count"]),
            })
        return web.json_response({"ok": True, "countries": payload})

    async def handle_buy(request: web.Request) -> web.Response:
        user, err_resp = await get_authed_user(request)
        if err_resp:
            return err_resp
        body = await request.json()
        service = str(body.get("service", "")).strip().lower()
        country = str(body.get("country", "")).strip().lower()
        operator = str(body.get("operator", "")).strip().lower()

        offers = await fivesim.get_service_offers(service)
        selected = next((o for o in offers if o["country"] == country and o["operator"] == operator), None)
        if not selected:
            return web.json_response({"ok": False, "error": "Stock khatam ho gaya hai, refresh karein."})

        price = float(selected["price"])
        bal = get_balance(user["id"])
        if bal < price:
            return web.json_response({
                "ok": False,
                "error": f"Balance kam hai! Required: {format_price(price)}, Balance: {format_price(bal)}",
            })

        order_data, err = await fivesim.buy_activation(country, operator, service)
        if err or not order_data:
            return web.json_response({"ok": False, "error": err or "Purchase failed"})

        order_id = int(order_data["id"])
        phone = str(order_data["phone"])
        new_bal = change_balance(user["id"], -price)
        create_order_record(order_id, user["id"], service, country, operator, phone, price, "PENDING")

        flag, cname = country_flag_and_name(country)
        try:
            await bot.send_message(
                user["id"],
                "✅ <b>Number Purchased (Mini App)</b>\n\n"
                f"🆔 Order ID: <code>{order_id}</code>\n"
                f"{service_icon(service)} Service: <b>{service_label(service)}</b>\n"
                f"{flag} Country: <b>{cname}</b>\n"
                f"📱 Phone: <code>{phone}</code>\n"
                f"💸 Cost: <b>{format_price(price)}</b>",
                reply_markup=order_action_keyboard(order_id),
            )
        except Exception:
            pass

        asyncio.create_task(poll_order_otp(bot, user["id"], order_id))

        return web.json_response({
            "ok": True,
            "balance": new_bal,
            "balance_formatted": format_price(new_bal),
            "order": {
                "order_id": order_id,
                "service": service,
                "service_name": service_label(service),
                "country": country,
                "country_name": cname,
                "phone": phone,
                "price": price,
                "status": "PENDING",
                "sms_code": "",
            },
        })

    async def handle_order_status(request: web.Request) -> web.Response:
        user, err_resp = await get_authed_user(request)
        if err_resp:
            return err_resp
        order_id = int(request.match_info["order_id"])
        rec = get_order_record(order_id)
        if not rec or int(rec["user_id"]) != user["id"]:
            return web.json_response({"ok": False, "error": "Order not found"}, status=404)

        if rec["status"] == "PENDING":
            data = await fivesim.check_order(order_id)
            if data:
                sms_list = data.get("sms") or []
                status = str(data.get("status", "")).upper()
                if sms_list:
                    latest = sms_list[-1]
                    code = str(latest.get("code") or latest.get("text") or "N/A")
                    update_order_status(order_id, "RECEIVED", code)
                    await fivesim.finish_order(order_id)
                    rec["status"] = "RECEIVED"
                    rec["sms_code"] = code
                elif status in {"CANCELED", "TIMEOUT", "BANNED"}:
                    refund_order_once(order_id, status)
                    rec["status"] = status

        _, cname = country_flag_and_name(rec["country"])
        bal = get_balance(user["id"])
        return web.json_response({
            "ok": True,
            "balance_formatted": format_price(bal),
            "order": {
                "order_id": rec["order_id"],
                "service": rec["service"],
                "service_name": service_label(rec["service"]),
                "country": rec["country"],
                "country_name": cname,
                "phone": rec["phone"],
                "price": rec["price"],
                "status": rec["status"],
                "sms_code": rec["sms_code"],
            },
        })

    async def handle_cancel_order(request: web.Request) -> web.Response:
        user, err_resp = await get_authed_user(request)
        if err_resp:
            return err_resp
        order_id = int(request.match_info["order_id"])
        rec = get_order_record(order_id)
        if not rec or int(rec["user_id"]) != user["id"]:
            return web.json_response({"ok": False, "error": "Order not found"}, status=404)
        if rec["status"] != "PENDING":
            return web.json_response({"ok": False, "error": "Order already closed"})
        await fivesim.cancel_order(order_id)
        refund_order_once(order_id, "CANCELED")
        bal = get_balance(user["id"])
        return web.json_response({"ok": True, "balance_formatted": format_price(bal)})

    async def handle_orders_list(request: web.Request) -> web.Response:
        user, err_resp = await get_authed_user(request)
        if err_resp:
            return err_resp
        rows = get_user_orders(user["id"], limit=20)
        orders = []
        for r in rows:
            _, cname = country_flag_and_name(r["country"])
            orders.append({
                "order_id": r["order_id"],
                "service_name": service_label(r["service"]),
                "country_name": cname,
                "phone": r["phone"],
                "status": r["status"],
                "sms_code": r["sms_code"],
            })
        return web.json_response({"ok": True, "orders": orders})

    app.router.add_get("/", handle_index)
    app.router.add_get("/api/me", handle_me)
    app.router.add_get("/api/services", handle_services)
    app.router.add_get("/api/countries", handle_countries)
    app.router.add_post("/api/buy", handle_buy)
    app.router.add_get("/api/order/{order_id}", handle_order_status)
    app.router.add_post("/api/cancel/{order_id}", handle_cancel_order)
    app.router.add_get("/api/orders", handle_orders_list)
    return app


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

    # Start embedded Mini App HTTP server (Railway routes $PORT here)
    web_app = create_web_app(bot)
    runner = web.AppRunner(web_app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()
    logger.info("Mini App Web Server listening on 0.0.0.0:%s (WEBAPP_URL=%s)", PORT, WEBAPP_URL or "not set")

    if WEBAPP_URL:
        try:
            await bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(text="👑 OTP KING", web_app=WebAppInfo(url=WEBAPP_URL))
            )
        except Exception as exc:
            logger.warning("Could not set chat menu button: %s", exc)

    logger.info("OTP KING Bot is starting... Force channel: %s", FORCE_CHANNEL)
    try:
        await dp.start_polling(bot)
    finally:
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
