# meta developer: @pixelazer_modules
# meta banner: https://raw.githubusercontent.com/gardenyab/modules/refs/heads/main/assets/pixelazer_m_colorpick.png
# scope: heroku_min 2.0.0
# scope: inline
# requires: pillow

__version__ = (1, 0, 0)

import colorsys
import html
import io
import logging
import math
import re

from herokutl.tl.types import Message
from PIL import Image, ImageDraw, ImageFont

from heroku import loader, utils

logger = logging.getLogger(__name__)

_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6}|[0-9a-fA-F]{3})$")
_RGB_RE = re.compile(r"^(?:rgb\s*\(\s*)?(\d{1,3})\s*[,\s]\s*(\d{1,3})\s*[,\s]\s*(\d{1,3})\s*\)?$", re.IGNORECASE)


def _esc_attr(value: str) -> str:
    return html.escape(str(value), quote=True)


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    return f"#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}"


def _rgb_to_hsl(rgb: tuple[int, int, int]) -> tuple[int, int, int]:
    r, g, b = (c / 255.0 for c in rgb)
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    return round(h * 360), round(s * 100), round(l * 100)


def _relative_luminance(rgb: tuple[int, int, int]) -> float:
    def _chan(c: int) -> float:
        v = c / 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4

    return 0.2126 * _chan(rgb[0]) + 0.7152 * _chan(rgb[1]) + 0.0722 * _chan(rgb[2])


def _contrast_color(rgb: tuple[int, int, int]) -> tuple[int, int, int]:
    return (18, 18, 18) if _relative_luminance(rgb) > 0.35 else (245, 245, 245)


def _color_distance(c1: tuple[int, int, int], c2: tuple[int, int, int]) -> float:
    return math.sqrt(sum((a - b) ** 2 for a, b in zip(c1, c2)))


def _parse_color_arg(raw: str) -> tuple[int, int, int] | None:
    text = raw.strip()
    m_hex = _HEX_RE.match(text)
    if m_hex:
        h = m_hex.group(1)
        if len(h) == 3:
            h = "".join(ch * 2 for ch in h)
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)

    m_rgb = _RGB_RE.match(text)
    if m_rgb:
        vals = tuple(int(m_rgb.group(i)) for i in (1, 2, 3))
        if all(0 <= v <= 255 for v in vals):
            return vals  # type: ignore[return-value]
    return None


def _load_font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _render_swatch_png(rgb: tuple[int, int, int], index: int, share_pct: float | None = None) -> io.BytesIO:
    width, height = 960, 540
    img = Image.new("RGB", (width, height), rgb)
    draw = ImageDraw.Draw(img)

    fg = _contrast_color(rgb)
    hex_code = _rgb_to_hex(rgb)
    rgb_label = f"RGB({rgb[0]}, {rgb[1]}, {rgb[2]})"
    sub_label = f"{rgb_label}  •  {share_pct:.1f}%" if share_pct is not None else rgb_label

    font_big = _load_font(48)
    font_small = _load_font(24)

    # Subtle bottom bar for readability
    bar_h = 124
    overlay_rgb = (
        max(0, rgb[0] - 24) if fg == (245, 245, 245) else min(255, rgb[0] + 24),
        max(0, rgb[1] - 24) if fg == (245, 245, 245) else min(255, rgb[1] + 24),
        max(0, rgb[2] - 24) if fg == (245, 245, 245) else min(255, rgb[2] + 24),
    )
    draw.rectangle([(0, height - bar_h), (width, height)], fill=overlay_rgb)

    draw.text((36, height - bar_h + 18), hex_code, fill=fg, font=font_big)
    draw.text((36, height - bar_h + 76), sub_label, fill=fg, font=font_small)

    bio = io.BytesIO()
    bio.name = f"color_{index}_{hex_code[1:]}.png"
    img.save(bio, format="PNG")
    bio.seek(0)
    return bio


def _build_color_entry(rgb: tuple[int, int, int], share_pct: float | None = None) -> dict:
    h, s, l = _rgb_to_hsl(rgb)
    return {
        "rgb": rgb,
        "hex": _rgb_to_hex(rgb),
        "rgb_str": f"{rgb[0]}, {rgb[1]}, {rgb[2]}",
        "hsl_str": f"{h}°, {s}%, {l}%",
        "share": share_pct,
    }


def _extract_dominant_colors(data_bytes: bytes, count: int = 3) -> tuple[list[dict], list[io.BytesIO]]:
    bio = io.BytesIO(data_bytes)
    with Image.open(bio) as src:
        src.thumbnail((160, 160))
        if src.mode in ("RGBA", "LA") or ("transparency" in src.info):
            rgba = src.convert("RGBA")
            opaque_pixels = [px[:3] for px in rgba.getdata() if px[3] >= 128]
            if not opaque_pixels:
                opaque_pixels = [px[:3] for px in rgba.getdata()]
            side = max(1, int(math.ceil(math.sqrt(len(opaque_pixels)))))
            work = Image.new("RGB", (side, side))
            padded = opaque_pixels + [opaque_pixels[-1]] * (side * side - len(opaque_pixels))
            work.putdata(padded[: side * side])
        else:
            work = src.convert("RGB")

    quantized = work.quantize(colors=16, method=Image.Quantize.MEDIANCUT)
    palette = quantized.getpalette() or []
    counts = quantized.getcolors() or []
    total_pixels = sum(c for c, _ in counts) or 1

    clusters: list[tuple[int, tuple[int, int, int]]] = []
    for px_count, idx in sorted(counts, reverse=True):
        base = idx * 3
        if base + 2 >= len(palette):
            continue
        rgb = (int(palette[base]), int(palette[base + 1]), int(palette[base + 2]))
        clusters.append((px_count, rgb))

    chosen: list[tuple[int, tuple[int, int, int]]] = []
    for min_dist in (42.0, 20.0, 0.0):
        for px_count, rgb in clusters:
            if len(chosen) >= count:
                break
            if any(c_rgb == rgb for _, c_rgb in chosen):
                continue
            if all(_color_distance(rgb, c_rgb) >= min_dist for _, c_rgb in chosen):
                chosen.append((px_count, rgb))
        if len(chosen) >= count:
            break

    if not chosen and clusters:
        chosen = [clusters[0]]

    # Pad to 3 if image was solid / had fewer than 3 distinct colors
    while len(chosen) < count and chosen:
        chosen.append(chosen[-1])

    entries: list[dict] = []
    swatches: list[io.BytesIO] = []
    for idx, (px_count, rgb) in enumerate(chosen[:count], start=1):
        share = (px_count / total_pixels) * 100.0
        entries.append(_build_color_entry(rgb, share))
        swatches.append(_render_swatch_png(rgb, idx, share))

    return entries, swatches


def _generate_shades_for_color(rgb: tuple[int, int, int]) -> tuple[list[dict], list[io.BytesIO]]:
    def _mix(c: tuple[int, int, int], target: tuple[int, int, int], t: float) -> tuple[int, int, int]:
        return tuple(round(a + (b - a) * t) for a, b in zip(c, target))  # type: ignore[return-value]

    palette = [
        rgb,
        _mix(rgb, (255, 255, 255), 0.35),
        _mix(rgb, (0, 0, 0), 0.35),
    ]
    entries = [_build_color_entry(c) for c in palette]
    swatches = [_render_swatch_png(c, idx) for idx, c in enumerate(palette, start=1)]
    return entries, swatches


@loader.tds
class ColorPick(loader.Module):
    """Extract top 3 dominant colors from any image with 3 swatch photos and Rich copy buttons"""

    strings = {
        "name": "ColorPick",
        "no_input": (
            "❌ <b>Reply to an image/sticker</b> or pass a HEX/RGB color.\n"
            "Examples: <code>{prefix}colorpick</code> (reply) or <code>{prefix}colorpick #3B82F6</code>"
        ),
        "analyzing": "🎨 <b>Extracting dominant colors...</b>",
        "failed": "❌ <b>Failed to process image:</b> <code>{err}</code>",
        "title_image": "🎨 Dominant Palette (Top 3)",
        "title_color": "🎨 Color & Shades",
        "col_idx": "#",
        "col_hex": "HEX",
        "col_rgb": "RGB",
        "col_hsl": "HSL",
        "col_share": "Share",
        "btn_copy": "📋 Copy {hex}",
    }

    strings_ru = {
        "_cls_doc": "Извлекает 3 основных цвета из картинки, прикрепляет 3 фото-свотча и Rich-палитру",
        "_cmd_doc_colorpick": "(ответ на фото/стикер или #HEX / R,G,B) — палитра из 3 основных цветов + 3 фото",
        "no_input": (
            "❌ <b>Ответьте на фото/стикер/файл</b> или укажите HEX/RGB цвет.\n"
            "Примеры: <code>{prefix}colorpick</code> (реплаем) или <code>{prefix}colorpick #3B82F6</code>"
        ),
        "analyzing": "🎨 <b>Определяю 3 основных цвета...</b>",
        "failed": "❌ <b>Не удалось обработать изображение:</b> <code>{err}</code>",
        "title_image": "🎨 Палитра из 3 основных цветов",
        "title_color": "🎨 Цвет и оттенки",
        "col_idx": "#",
        "col_hex": "HEX",
        "col_rgb": "RGB",
        "col_hsl": "HSL",
        "col_share": "Доля",
        "btn_copy": "📋 {hex}",
    }

    def _build_rich_palette(self, entries: list[dict], title: str) -> str:
        has_share = any(e["share"] is not None for e in entries)
        header_cells = [
            f'<th align="center">{utils.escape_html(self.strings["col_idx"])}</th>',
            f'<th align="left">{utils.escape_html(self.strings["col_hex"])}</th>',
            f'<th align="left">{utils.escape_html(self.strings["col_rgb"])}</th>',
            f'<th align="left">{utils.escape_html(self.strings["col_hsl"])}</th>',
        ]
        if has_share:
            header_cells.append(f'<th align="right">{utils.escape_html(self.strings["col_share"])}</th>')

        rows = [f"<tr>{''.join(header_cells)}</tr>"]
        buttons: list[str] = []

        for idx, entry in enumerate(entries, start=1):
            cells = [
                f'<th align="center">{idx}</th>',
                f'<td align="left"><code>{utils.escape_html(entry["hex"])}</code></td>',
                f'<td align="left"><code>{utils.escape_html(entry["rgb_str"])}</code></td>',
                f'<td align="left"><code>{utils.escape_html(entry["hsl_str"])}</code></td>',
            ]
            if has_share:
                share_str = f"{entry['share']:.1f}%" if entry["share"] is not None else "—"
                cells.append(f'<td align="right">{utils.escape_html(share_str)}</td>')
            rows.append(f"<tr>{''.join(cells)}</tr>")

            style = ' style="primary"' if idx == 1 else ""
            buttons.append(
                f'<tg-button type="copy_text" text="{_esc_attr(entry["hex"])}"{style}>'
                f'{_esc_attr(self.strings["btn_copy"].format(hex=entry["hex"]))}'
                f"</tg-button>"
            )

        return (
            f"<details open>"
            f"<summary><b>{utils.escape_html(title)}</b></summary>"
            f"<table bordered>{''.join(rows)}</table>"
            f"<tg-button-row>{''.join(buttons)}</tg-button-row>"
            f"</details>"
        )

    @loader.command(aliases=["cpick", "palette", "color"])
    async def colorpickcmd(self, message: Message):
        """(reply to image or #HEX / R,G,B) — extract 3 dominant colors with 3 swatch photos"""
        raw = (utils.get_args_raw(message) or "").strip()
        prefix = self.get_prefix()

        target = message if (message.photo or message.document or message.sticker) else None
        if target is None and message.is_reply:
            reply = await message.get_reply_message()
            if reply and (reply.photo or reply.document or reply.sticker):
                target = reply

        parsed_rgb = _parse_color_arg(raw) if raw and target is None else None
        if target is None and parsed_rgb is None:
            await utils.answer(
                message,
                self.strings["no_input"].format(prefix=utils.escape_html(prefix)),
            )
            return

        status = await utils.answer(message, self.strings["analyzing"])
        chat_id = utils.get_chat_id(message)
        reply_to = getattr(target, "id", None) or getattr(message, "reply_to_msg_id", None)

        try:
            if target is not None:
                data_bytes = await target.download_media(bytes)
                if not isinstance(data_bytes, (bytes, bytearray)):
                    raise ValueError("Empty media payload")
                entries, swatches = await utils.run_sync(_extract_dominant_colors, bytes(data_bytes), 3)
                title = self.strings["title_image"]
            else:
                entries, swatches = await utils.run_sync(_generate_shades_for_color, parsed_rgb)
                title = self.strings["title_color"]
        except Exception as exc:
            logger.debug("ColorPick failed: %s", exc, exc_info=True)
            await utils.answer(
                status,
                self.strings["failed"].format(err=utils.escape_html(str(exc))),
            )
            return

        await self._client.send_file(
            chat_id,
            swatches,
            reply_to=reply_to,
        )

        rich_html = self._build_rich_palette(entries, title)
        await utils.answer(status, rich_html, rich=True)
