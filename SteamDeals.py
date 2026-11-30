# meta developer: @pixelazer_modules
# meta banner: https://raw.githubusercontent.com/gardenyab/modules/refs/heads/main/assets/pixelazer_m_steamdeals.png
# scope: heroku_min 2.0.0
# scope: inline
# requires: aiohttp

__version__ = (1, 0, 0)

from datetime import datetime, timezone
import html
import logging
from urllib.parse import quote_plus

import aiohttp
from herokutl.tl.types import Message

from heroku import loader, utils

logger = logging.getLogger(__name__)

_REQUEST_TIMEOUT = 12

_CURRENCY_SYMBOLS = {
    "RUB": "₽",
    "USD": "$",
    "EUR": "€",
    "KZT": "₸",
    "UAH": "₴",
    "TRY": "₺",
    "GBP": "£",
    "BRL": "R$",
    "PLN": "zł",
}

_CURRENCY_TO_CC = {
    "RUB": "ru",
    "KZT": "kz",
    "UAH": "ua",
    "USD": "us",
    "EUR": "de",
    "TRY": "tr",
    "GBP": "gb",
    "BRL": "br",
    "PLN": "pl",
}


def _esc_attr(value: str) -> str:
    return html.escape(str(value), quote=True)


def _fmt_price(minor_units: int | None, currency: str | None) -> str:
    if minor_units is None:
        return "—"
    if minor_units == 0:
        return "Free"
    amount = minor_units / 100.0
    sym = _CURRENCY_SYMBOLS.get((currency or "").upper(), (currency or "").upper())
    if amount.is_integer():
        formatted = f"{int(amount):,}".replace(",", " ")
    else:
        formatted = f"{amount:,.2f}".replace(",", " ")
    return f"{formatted} {sym}".strip()


def _parse_args(raw: str, default_cc: str) -> tuple[str, str, bool]:
    """Parse optional -c <cc> and -d (discounts only) flags from command args."""
    tokens = raw.split()
    cc = default_cc
    only_discounts = False
    query_parts: list[str] = []

    i = 0
    while i < len(tokens):
        tok = tokens[i]
        low = tok.lower()
        if low in ("-c", "--cc", "-r", "--region") and i + 1 < len(tokens):
            candidate = tokens[i + 1].strip().lower()
            if candidate.isalpha() and len(candidate) == 2:
                cc = candidate
                i += 2
                continue
        if low in ("-d", "--discounts", "--sale"):
            only_discounts = True
            i += 1
            continue
        query_parts.append(tok)
        i += 1

    return " ".join(query_parts).strip(), cc, only_discounts


@loader.tds
class SteamDeals(loader.Module):
    """Search Steam games and track current Steam discounts with regional prices"""

    strings = {
        "name": "SteamDeals",
        "_cfg_currency": "Steam Store currency (determines store region)",
        "_cfg_max_results": "Maximum number of games to display",
        "_cfg_only_discounts": "In search mode, show only games with an active discount",
        "loading_top": "🎮 <b>Fetching top Steam discounts (region: {cc})...</b>",
        "loading_search": "🔍 <b>Searching Steam for</b> <code>{query}</code> <b>(region: {cc})...</b>",
        "fetch_error": "❌ <b>Steam API error:</b> <code>{err}</code>",
        "not_found": "❌ <b>No games found for</b> <code>{query}</code> (region: <code>{cc}</code>).",
        "no_discounts": "ℹ️ <b>Games found for</b> <code>{query}</code>, <b>but none are currently on sale.</b>",
        "top_title": "🔥 Top Steam Discounts ({cc})",
        "search_title": "🎮 Steam Search: {query} ({cc})",
        "col_game": "Game",
        "col_disc": "Discount",
        "col_price": "Price",
        "lbl_old": "Old price",
        "lbl_new": "Current price",
        "lbl_discount": "Discount",
        "lbl_until": "Ends",
        "lbl_meta": "Metascore",
        "free_label": "Free / F2P",
        "btn_steam": "🛒 Steam Store",
        "btn_steamdb": "📊 SteamDB",
        "btn_copy": "📋 Copy link",
    }

    strings_ru = {
        "_cls_doc": "Поиск игр и текущих скидок в Steam с учётом региональных цен",
        "_cmd_doc_steamdeals": "[-d] [-c регион] [запрос] — топ скидок Steam или поиск игры со скидками",
        "_cfg_currency": "Валюта магазина Steam (определяет регион цен)",
        "_cfg_max_results": "Максимум игр в ответе",
        "_cfg_only_discounts": "При поиске показывать только игры со скидкой",
        "loading_top": "🎮 <b>Загружаю топ скидок Steam (регион: {cc})...</b>",
        "loading_search": "🔍 <b>Ищу в Steam:</b> <code>{query}</code> <b>(регион: {cc})...</b>",
        "fetch_error": "❌ <b>Ошибка Steam API:</b> <code>{err}</code>",
        "not_found": "❌ <b>Ничего не найдено по запросу</b> <code>{query}</code> (регион: <code>{cc}</code>).",
        "no_discounts": "ℹ️ <b>По запросу</b> <code>{query}</code> <b>игры есть, но сейчас без скидок.</b>",
        "top_title": "🔥 Топ скидок Steam ({cc})",
        "search_title": "🎮 Поиск в Steam: {query} ({cc})",
        "col_game": "Игра",
        "col_disc": "Скидка",
        "col_price": "Цена",
        "lbl_old": "Старая цена",
        "lbl_new": "Цена сейчас",
        "lbl_discount": "Скидка",
        "lbl_until": "До",
        "lbl_meta": "Metascore",
        "free_label": "Бесплатно",
        "btn_steam": "🛒 В Steam",
        "btn_steamdb": "📊 SteamDB",
        "btn_copy": "📋 Ссылка",
    }

    def __init__(self):
        self.config = loader.ModuleConfig(
            loader.ConfigValue(
                "currency",
                "RUB",
                lambda: self.strings["_cfg_currency"],
                validator=loader.validators.Choice(list(_CURRENCY_TO_CC.keys())),
            ),
            loader.ConfigValue(
                "max_results",
                10,
                lambda: self.strings["_cfg_max_results"],
                validator=loader.validators.Integer(minimum=1, maximum=20),
            ),
            loader.ConfigValue(
                "only_discounts",
                False,
                lambda: self.strings["_cfg_only_discounts"],
                validator=loader.validators.Boolean(),
            ),
        )

    def _is_ru(self) -> bool:
        return self.strings["col_game"] == "Игра"

    async def _fetch_json(self, url: str) -> dict:
        timeout = aiohttp.ClientTimeout(total=_REQUEST_TIMEOUT)
        headers = {"User-Agent": "Heroku-SteamDeals/1.0"}
        async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
            async with session.get(url) as resp:
                if resp.status != 200:
                    raise RuntimeError(f"HTTP {resp.status}")
                return await resp.json(content_type=None)

    def _normalize_specials(self, data: dict) -> list[dict]:
        raw_items = (data.get("specials") or {}).get("items") or []
        seen: set[int] = set()
        items: list[dict] = []
        for it in raw_items:
            if not isinstance(it, dict):
                continue
            appid = it.get("id")
            if not isinstance(appid, int) or appid in seen:
                continue
            seen.add(appid)
            discount = int(it.get("discount_percent") or 0)
            if discount <= 0:
                continue
            items.append(
                {
                    "id": appid,
                    "name": str(it.get("name") or f"App {appid}"),
                    "discount": discount,
                    "initial": it.get("original_price"),
                    "final": it.get("final_price"),
                    "currency": it.get("currency"),
                    "expiration": it.get("discount_expiration"),
                    "metascore": None,
                }
            )
        items.sort(key=lambda x: (-x["discount"], x["name"].casefold()))
        return items

    def _normalize_search(self, data: dict, only_discounts: bool) -> list[dict]:
        raw_items = data.get("items") or []
        items: list[dict] = []
        for it in raw_items:
            if not isinstance(it, dict):
                continue
            appid = it.get("id")
            if not isinstance(appid, int):
                continue
            price = it.get("price") or {}
            initial = price.get("initial")
            final = price.get("final")
            currency = price.get("currency")
            discount = 0
            if isinstance(initial, int) and isinstance(final, int) and initial > final >= 0:
                discount = round((1.0 - (final / initial)) * 100)
            if only_discounts and discount <= 0:
                continue
            items.append(
                {
                    "id": appid,
                    "name": str(it.get("name") or f"App {appid}"),
                    "discount": discount,
                    "initial": initial,
                    "final": final,
                    "currency": currency,
                    "expiration": None,
                    "metascore": it.get("metascore"),
                }
            )
        items.sort(key=lambda x: (-x["discount"], x["name"].casefold()))
        return items

    def _build_rich_response(self, title: str, items: list[dict]) -> str:
        max_results = max(1, int(self.config["max_results"] or 10))
        shown = items[:max_results]

        # Summary table
        summary_rows = [
            f'<tr><th align="left">{utils.escape_html(self.strings["col_game"])}</th>'
            f'<th align="center">{utils.escape_html(self.strings["col_disc"])}</th>'
            f'<th align="right">{utils.escape_html(self.strings["col_price"])}</th></tr>'
        ]
        for item in shown:
            disc_str = f"-{item['discount']}%" if item["discount"] > 0 else "—"
            if item["final"] is None:
                price_str = self.strings["free_label"]
            else:
                price_str = _fmt_price(item["final"], item["currency"])
            summary_rows.append(
                f'<tr><td align="left"><b>{utils.escape_html(item["name"])}</b></td>'
                f'<td align="center"><code>{utils.escape_html(disc_str)}</code></td>'
                f'<td align="right"><code>{utils.escape_html(price_str)}</code></td></tr>'
            )

        blocks = [
            f"<details open>"
            f"<summary><b>{utils.escape_html(title)}</b> ({len(shown)})</summary>"
            f"<table bordered>{''.join(summary_rows)}</table>"
            f"</details>"
        ]

        # Per-game details with action buttons
        for idx, item in enumerate(shown, start=1):
            store_url = f"https://store.steampowered.com/app/{item['id']}/"
            steamdb_url = f"https://steamdb.info/app/{item['id']}/"
            disc_badge = f" (-{item['discount']}%)" if item["discount"] > 0 else ""

            detail_rows: list[str] = []
            if item["discount"] > 0 and item["initial"] is not None:
                detail_rows.append(
                    f'<tr><th align="left">{utils.escape_html(self.strings["lbl_old"])}</th>'
                    f'<td align="left"><s>{utils.escape_html(_fmt_price(item["initial"], item["currency"]))}</s></td></tr>'
                )
            price_val = (
                self.strings["free_label"]
                if item["final"] is None
                else _fmt_price(item["final"], item["currency"])
            )
            detail_rows.append(
                f'<tr><th align="left">{utils.escape_html(self.strings["lbl_new"])}</th>'
                f'<td align="left"><b>{utils.escape_html(price_val)}</b></td></tr>'
            )
            if item["discount"] > 0:
                detail_rows.append(
                    f'<tr><th align="left">{utils.escape_html(self.strings["lbl_discount"])}</th>'
                    f'<td align="left"><code>-{item["discount"]}%</code></td></tr>'
                )
            if item["expiration"]:
                dt = datetime.fromtimestamp(int(item["expiration"]), tz=timezone.utc)
                detail_rows.append(
                    f'<tr><th align="left">{utils.escape_html(self.strings["lbl_until"])}</th>'
                    f'<td align="left"><code>{dt.strftime("%d.%m.%Y %H:%M UTC")}</code></td></tr>'
                )
            if item["metascore"]:
                detail_rows.append(
                    f'<tr><th align="left">{utils.escape_html(self.strings["lbl_meta"])}</th>'
                    f'<td align="left"><b>{utils.escape_html(str(item["metascore"]))}</b>/100</td></tr>'
                )

            blocks.append(
                f"<details>"
                f"<summary><b>{idx}. {utils.escape_html(item['name'])}{utils.escape_html(disc_badge)}</b></summary>"
                f"<table bordered>{''.join(detail_rows)}</table>"
                "<tg-button-row>"
                f'<tg-button type="url" url="{_esc_attr(store_url)}" style="primary">{_esc_attr(self.strings["btn_steam"])}</tg-button>'
                f'<tg-button type="url" url="{_esc_attr(steamdb_url)}">{_esc_attr(self.strings["btn_steamdb"])}</tg-button>'
                f'<tg-button type="copy_text" text="{_esc_attr(store_url)}">{_esc_attr(self.strings["btn_copy"])}</tg-button>'
                "</tg-button-row>"
                "</details>"
            )

        return "\n".join(blocks)

    @loader.command(aliases=["steamsale", "ssale", "sdeals"])
    async def steamdealscmd(self, message: Message):
        """[-d] [-c region] [query] — top Steam discounts or game discount search"""
        raw = (utils.get_args_raw(message) or "").strip()
        selected_currency = (self.config["currency"] or "RUB").upper()
        default_cc = _CURRENCY_TO_CC.get(selected_currency, "ru")
        query, cc, flag_discounts = _parse_args(raw, default_cc)
        only_discounts = flag_discounts or bool(self.config["only_discounts"])
        lang = "russian" if self._is_ru() else "english"

        if not query:
            status = await utils.answer(
                message,
                self.strings["loading_top"].format(cc=utils.escape_html(cc.upper())),
            )
            url = f"https://store.steampowered.com/api/featuredcategories/?cc={cc}&l={lang}"
            try:
                data = await self._fetch_json(url)
            except Exception as exc:
                await utils.answer(
                    status,
                    self.strings["fetch_error"].format(err=utils.escape_html(str(exc))),
                )
                return

            items = self._normalize_specials(data)
            if not items:
                await utils.answer(
                    status,
                    self.strings["not_found"].format(
                        query="specials",
                        cc=utils.escape_html(cc.upper()),
                    ),
                )
                return

            title = self.strings["top_title"].format(cc=cc.upper())
            await utils.answer(status, self._build_rich_response(title, items), rich=True)
            return

        status = await utils.answer(
            message,
            self.strings["loading_search"].format(
                query=utils.escape_html(query),
                cc=utils.escape_html(cc.upper()),
            ),
        )
        url = f"https://store.steampowered.com/api/storesearch/?term={quote_plus(query)}&l={lang}&cc={cc}"
        try:
            data = await self._fetch_json(url)
        except Exception as exc:
            await utils.answer(
                status,
                self.strings["fetch_error"].format(err=utils.escape_html(str(exc))),
            )
            return

        all_items = self._normalize_search(data, only_discounts=False)
        if not all_items:
            await utils.answer(
                status,
                self.strings["not_found"].format(
                    query=utils.escape_html(query),
                    cc=utils.escape_html(cc.upper()),
                ),
            )
            return

        items = [x for x in all_items if x["discount"] > 0] if only_discounts else all_items
        if not items:
            await utils.answer(
                status,
                self.strings["no_discounts"].format(query=utils.escape_html(query)),
            )
            return

        title = self.strings["search_title"].format(query=query, cc=cc.upper())
        await utils.answer(status, self._build_rich_response(title, items), rich=True)
