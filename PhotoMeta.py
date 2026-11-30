# meta developer: @pixelazer_modules
# scope: heroku_min 2.0.0
# scope: inline
# requires: pillow
# meta banner: https://raw.githubusercontent.com/gardenyab/modules/refs/heads/main/assets/pixelazer_m_photometa.png.png

__version__ = (1, 0, 0)

import html
import io
import json
import logging
import math
import re
import xml.etree.ElementTree as ET

from herokutl.tl.types import Message
from PIL import ExifTags, Image

from heroku import loader, utils

logger = logging.getLogger(__name__)

_GPS_TAG_MAP = getattr(ExifTags, "GPSTAGS", {})
_IFD_KEYS = [
    ("Exif", getattr(getattr(ExifTags, "IFD", None), "Exif", 0x8769)),
    ("GPSInfo", getattr(getattr(ExifTags, "IFD", None), "GPSInfo", 0x8825)),
    ("Interop", getattr(getattr(ExifTags, "IFD", None), "Interop", 0xA005)),
]


def _esc_attr(value: str) -> str:
    return html.escape(str(value), quote=True)


def _to_float(val) -> float | None:
    try:
        if isinstance(val, tuple) and len(val) == 2:
            num, den = val
            return float(num) / float(den) if den else None
        return float(val)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def _clean_value(val, max_len: int = 300) -> str:
    if isinstance(val, bytes):
        try:
            decoded = val.decode("utf-8", errors="replace").strip("\x00 \t\r\n")
            if decoded and all(ch.isprintable() or ch in "\n\r\t" for ch in decoded):
                text = decoded
            else:
                text = f"<bytes: {len(val)} B>"
        except Exception:
            text = f"<bytes: {len(val)} B>"
    elif isinstance(val, (list, tuple)):
        if len(val) > 12:
            text = ", ".join(str(x) for x in val[:12]) + f", ... (+{len(val) - 12})"
        else:
            text = ", ".join(str(x) for x in val)
    else:
        text = str(val).strip("\x00")

    if len(text) > max_len:
        return text[: max_len - 1] + "…"
    return text


def _dms_to_decimal(dms, ref: str | None) -> float | None:
    if not isinstance(dms, (list, tuple)) or len(dms) < 3:
        return None
    deg = _to_float(dms[0])
    mins = _to_float(dms[1])
    secs = _to_float(dms[2])
    if deg is None or mins is None or secs is None:
        return None
    dec = deg + mins / 60.0 + secs / 3600.0
    if ref and str(ref).strip().upper() in ("S", "W"):
        dec = -dec
    return round(dec, 6)


def _fmt_exposure(val) -> str:
    fval = _to_float(val)
    if fval is None or fval <= 0:
        return _clean_value(val)
    if fval < 1:
        recip = round(1.0 / fval)
        return f"1/{recip} s"
    return f"{fval:g} s"


def _fmt_fnumber(val) -> str:
    fval = _to_float(val)
    if fval is None:
        return _clean_value(val)
    return f"f/{fval:g}"


def _fmt_focal(val) -> str:
    fval = _to_float(val)
    if fval is None:
        return _clean_value(val)
    return f"{fval:g} mm"


def _parse_xmp(raw_xmp: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    try:
        root = ET.fromstring(raw_xmp)
    except ET.ParseError:
        return fields

    for elem in root.iter():
        tag = elem.tag.rsplit("}", 1)[-1]
        text = (elem.text or "").strip()
        if text and tag not in ("RDF", "Description", "Seq", "Bag", "Alt", "li"):
            fields.setdefault(tag, _clean_value(text, 240))
        for attr_k, attr_v in elem.attrib.items():
            short_k = attr_k.rsplit("}", 1)[-1]
            if attr_v and short_k not in ("about", "parseType", "lang"):
                fields.setdefault(short_k, _clean_value(attr_v, 240))
    return fields


def _extract_metadata(data_bytes: bytes, file_name: str | None, mime_type: str | None, is_compressed: bool) -> dict:
    bio = io.BytesIO(data_bytes)
    with Image.open(bio) as img:
        width, height = img.size
        gcd = math.gcd(width, height) if width and height else 1
        aspect = f"{width // gcd}:{height // gcd}" if gcd else "—"
        mpix = round((width * height) / 1_000_000, 2) if width and height else 0.0

        basic = {
            "file_name": file_name or "—",
            "mime_type": mime_type or Image.MIME.get(img.format or "", "—"),
            "size_bytes": len(data_bytes),
            "format": img.format or "—",
            "mode": img.mode or "—",
            "dimensions": f"{width} × {height}",
            "megapixels": f"{mpix} MP",
            "aspect": aspect,
            "frames": getattr(img, "n_frames", 1),
            "is_animated": bool(getattr(img, "is_animated", False)),
            "is_compressed": is_compressed,
        }

        exif_all: dict[str, str] = {}
        gps_parsed: dict[str, str] = {}
        lat: float | None = None
        lon: float | None = None

        exif_obj = img.getexif()
        if exif_obj:
            for tag_id, val in exif_obj.items():
                tag_name = ExifTags.TAGS.get(tag_id, f"Tag_{tag_id}")
                if tag_name == "GPSInfo":
                    continue
                exif_all[str(tag_name)] = _clean_value(val)

            for ifd_name, ifd_id in _IFD_KEYS:
                if ifd_id is None:
                    continue
                try:
                    sub_ifd = exif_obj.get_ifd(ifd_id)
                except Exception:
                    continue
                if not sub_ifd:
                    continue

                if ifd_name == "GPSInfo":
                    lat = _dms_to_decimal(sub_ifd.get(2), sub_ifd.get(1))
                    lon = _dms_to_decimal(sub_ifd.get(4), sub_ifd.get(3))
                    for gtag_id, gval in sub_ifd.items():
                        gname = _GPS_TAG_MAP.get(gtag_id, f"GPS_{gtag_id}")
                        gps_parsed[str(gname)] = _clean_value(gval)
                else:
                    for stag_id, sval in sub_ifd.items():
                        sname = ExifTags.TAGS.get(stag_id, f"{ifd_name}_{stag_id}")
                        exif_all[str(sname)] = _clean_value(sval)

            # Formatted shooting summary
            camera_raw = {**exif_obj}
            try:
                exif_ifd = exif_obj.get_ifd(_IFD_KEYS[0][1])
                if exif_ifd:
                    camera_raw.update(exif_ifd)
            except Exception:
                pass
        else:
            camera_raw = {}

        shooting = {}
        make = exif_all.get("Make", "").strip()
        model = exif_all.get("Model", "").strip()
        if make or model:
            shooting["camera"] = model if make and model.lower().startswith(make.lower()) else f"{make} {model}".strip()
        if exif_all.get("LensModel") or exif_all.get("LensMake"):
            shooting["lens"] = f"{exif_all.get('LensMake', '')} {exif_all.get('LensModel', '')}".strip()
        if exif_all.get("DateTimeOriginal") or exif_all.get("DateTime"):
            shooting["taken_at"] = exif_all.get("DateTimeOriginal") or exif_all.get("DateTime")
        if exif_all.get("Software"):
            shooting["software"] = exif_all["Software"]

        if 37386 in camera_raw:  # FocalLength
            focal = _fmt_focal(camera_raw[37386])
            if 41989 in camera_raw:  # FocalLengthIn35mmFilm
                focal += f" ({camera_raw[41989]} mm eq.)"
            shooting["focal"] = focal
        if 33437 in camera_raw:  # FNumber
            shooting["aperture"] = _fmt_fnumber(camera_raw[33437])
        if 33434 in camera_raw:  # ExposureTime
            shooting["shutter"] = _fmt_exposure(camera_raw[33434])
        iso = camera_raw.get(34855) or camera_raw.get(34867)
        if iso is not None:
            shooting["iso"] = _clean_value(iso)

        # Extra info (PNG chunks, DPI, ICC, XMP, AI prompts, etc.)
        extra: dict[str, str] = {}
        xmp_fields: dict[str, str] = {}
        for k, v in (img.info or {}).items():
            key = str(k)
            if key == "exif":
                continue
            if key == "icc_profile" and isinstance(v, (bytes, bytearray)):
                extra["ICC Profile"] = f"{len(v)} bytes"
                continue
            if "xmp" in key.lower():
                raw_xmp = v.decode("utf-8", errors="replace") if isinstance(v, (bytes, bytearray)) else str(v)
                xmp_fields.update(_parse_xmp(raw_xmp))
                continue
            extra[key] = _clean_value(v, 500)

        return {
            "basic": basic,
            "shooting": shooting,
            "gps": {
                "lat": lat,
                "lon": lon,
                "altitude": _to_float(gps_parsed.get("GPSAltitude")) if "GPSAltitude" in gps_parsed else None,
                "raw": gps_parsed,
            },
            "exif": exif_all,
            "xmp": xmp_fields,
            "extra": extra,
        }


@loader.tds
class PhotoMeta(loader.Module):
    """Extract full metadata (EXIF, GPS, camera settings, PNG/XMP chunks) from photos and image files"""

    strings = {
        "name": "PhotoMeta",
        "_cfg_max_tags": "Maximum EXIF/extra tags to render in inline tables",
        "no_media": (
            "❌ <b>Reply to a photo or image file</b> (or attach one to the command).\n"
            "💡 Tip: send images as a <b>File</b> so Telegram does not strip EXIF/GPS metadata.\n"
            "Use <code>{prefix}photometa -j</code> to export metadata as JSON."
        ),
        "unsupported": "❌ <b>Could not read image metadata:</b> <code>{err}</code>",
        "reading": "🔍 <b>Reading image metadata...</b>",
        "sec_file": "🖼 File & Image",
        "sec_camera": "📷 Camera & Shooting",
        "sec_gps": "📍 GPS Location",
        "sec_extra": "🧩 Extra / XMP / Chunks",
        "sec_exif": "📋 All EXIF Tags ({count})",
        "lbl_name": "File",
        "lbl_format": "Format",
        "lbl_dim": "Resolution",
        "lbl_size": "Size",
        "lbl_frames": "Frames",
        "lbl_camera": "Camera",
        "lbl_lens": "Lens",
        "lbl_taken": "Taken",
        "lbl_soft": "Software",
        "lbl_settings": "Exposure",
        "lbl_coords": "Coordinates",
        "lbl_alt": "Altitude",
        "compressed_hint": (
            "⚠️ <i>This image was sent as a compressed Telegram photo, so EXIF/GPS tags were stripped by Telegram. "
            "Send it as an uncompressed File/Document to see full metadata.</i>"
        ),
        "no_exif": "ℹ️ <i>No EXIF metadata found in this image.</i>",
        "btn_maps": "🗺 Open in Maps",
        "btn_copy_coords": "📋 Copy coords",
        "json_caption": "📄 Full metadata JSON for <code>{name}</code>",
    }

    strings_ru = {
        "_cls_doc": "Извлечение полных метаданных из фото и изображений (EXIF, GPS, камера, XMP, PNG-чанки)",
        "_cmd_doc_photometa": "[-j] (ответ на фото/файл) — показать полные метаданные изображения",
        "_cfg_max_tags": "Максимум EXIF/доп. тегов в таблицах сообщения",
        "no_media": (
            "❌ <b>Ответьте на фото или файл-изображение</b> (либо прикрепите к команде).\n"
            "💡 Совет: отправляйте фото <b>файлом</b> (без сжатия), чтобы Telegram не вырезал EXIF и GPS.\n"
            "Флаг <code>{prefix}photometa -j</code> выгрузит все метаданные в <code>.json</code>."
        ),
        "unsupported": "❌ <b>Не удалось прочитать метаданные:</b> <code>{err}</code>",
        "reading": "🔍 <b>Читаю метаданные изображения...</b>",
        "sec_file": "🖼 Файл и изображение",
        "sec_camera": "📷 Камера и съёмка",
        "sec_gps": "📍 Геолокация (GPS)",
        "sec_extra": "🧩 Доп. теги / XMP / Чанки",
        "sec_exif": "📋 Все EXIF-теги ({count})",
        "lbl_name": "Файл",
        "lbl_format": "Формат",
        "lbl_dim": "Разрешение",
        "lbl_size": "Размер",
        "lbl_frames": "Кадры",
        "lbl_camera": "Камера",
        "lbl_lens": "Объектив",
        "lbl_taken": "Дата съёмки",
        "lbl_soft": "Софт",
        "lbl_settings": "Параметры",
        "lbl_coords": "Координаты",
        "lbl_alt": "Высота",
        "compressed_hint": (
            "⚠️ <i>Фото отправлено со сжатием Telegram, поэтому EXIF и GPS были удалены сервером. "
            "Отправьте изображение как файл (без сжатия), чтобы увидеть полные метаданные.</i>"
        ),
        "no_exif": "ℹ️ <i>EXIF-метаданные в этом изображении отсутствуют.</i>",
        "btn_maps": "🗺 Открыть на карте",
        "btn_copy_coords": "📋 Копировать координаты",
        "json_caption": "📄 Полные метаданные (JSON) для <code>{name}</code>",
    }

    def __init__(self):
        self.config = loader.ModuleConfig(
            loader.ConfigValue(
                "max_tags",
                60,
                lambda: self.strings["_cfg_max_tags"],
                validator=loader.validators.Integer(minimum=10, maximum=200),
            )
        )

    @staticmethod
    def _table_rows(pairs: list[tuple[str, str]]) -> str:
        return "".join(
            f'<tr><th align="left">{utils.escape_html(k)}</th>'
            f'<td align="left"><code>{utils.escape_html(v)}</code></td></tr>'
            for k, v in pairs
            if v
        )

    def _build_rich_report(self, meta: dict) -> str:
        basic = meta["basic"]
        shooting = meta["shooting"]
        gps = meta["gps"]
        exif = meta["exif"]
        extra = {**meta["extra"], **meta["xmp"]}
        max_tags = int(self.config["max_tags"] or 60)

        blocks: list[str] = []

        # 1. File & Image
        file_rows = [
            (self.strings["lbl_name"], basic["file_name"]),
            (
                self.strings["lbl_format"],
                f"{basic['format']} ({basic['mode']}) · {basic['mime_type']}",
            ),
            (
                self.strings["lbl_dim"],
                f"{basic['dimensions']} ({basic['megapixels']}, {basic['aspect']})",
            ),
            (self.strings["lbl_size"], utils.format_file_size(basic["size_bytes"])),
        ]
        if basic["frames"] > 1:
            file_rows.append((self.strings["lbl_frames"], str(basic["frames"])))

        blocks.append(
            f"<details open>"
            f"<summary><b>{utils.escape_html(self.strings['sec_file'])}</b></summary>"
            f"<table bordered>{self._table_rows(file_rows)}</table>"
            f"</details>"
        )

        # 2. Camera & Shooting
        cam_rows: list[tuple[str, str]] = []
        if shooting.get("camera"):
            cam_rows.append((self.strings["lbl_camera"], shooting["camera"]))
        if shooting.get("lens"):
            cam_rows.append((self.strings["lbl_lens"], shooting["lens"]))
        if shooting.get("taken_at"):
            cam_rows.append((self.strings["lbl_taken"], shooting["taken_at"]))
        if shooting.get("software"):
            cam_rows.append((self.strings["lbl_soft"], shooting["software"]))

        exposure_parts = [
            shooting[k]
            for k in ("focal", "aperture", "shutter")
            if shooting.get(k)
        ]
        if shooting.get("iso"):
            exposure_parts.append(f"ISO {shooting['iso']}")
        if exposure_parts:
            cam_rows.append((self.strings["lbl_settings"], " · ".join(exposure_parts)))

        if cam_rows:
            blocks.append(
                f"<details open>"
                f"<summary><b>{utils.escape_html(self.strings['sec_camera'])}</b></summary>"
                f"<table bordered>{self._table_rows(cam_rows)}</table>"
                f"</details>"
            )

        # 3. GPS
        if gps["lat"] is not None and gps["lon"] is not None:
            coords_str = f"{gps['lat']}, {gps['lon']}"
            gps_rows = [(self.strings["lbl_coords"], coords_str)]
            if gps["altitude"] is not None:
                gps_rows.append((self.strings["lbl_alt"], f"{gps['altitude']:g} m"))
            maps_url = f"https://maps.google.com/?q={gps['lat']},{gps['lon']}"
            blocks.append(
                f"<details open>"
                f"<summary><b>{utils.escape_html(self.strings['sec_gps'])}</b></summary>"
                f"<table bordered>{self._table_rows(gps_rows)}</table>"
                "<tg-button-row>"
                f'<tg-button type="url" url="{_esc_attr(maps_url)}" style="primary">{_esc_attr(self.strings["btn_maps"])}</tg-button>'
                f'<tg-button type="copy_text" text="{_esc_attr(coords_str)}">{_esc_attr(self.strings["btn_copy_coords"])}</tg-button>'
                "</tg-button-row>"
                "</details>"
            )

        # 4. Extra / XMP / PNG Chunks
        if extra:
            extra_items = list(extra.items())[:max_tags]
            blocks.append(
                f"<details>"
                f"<summary><b>{utils.escape_html(self.strings['sec_extra'])}</b> ({len(extra)})</summary>"
                f"<table bordered>{self._table_rows(extra_items)}</table>"
                f"</details>"
            )

        # 5. All EXIF tags
        if exif:
            exif_items = list(exif.items())[:max_tags]
            blocks.append(
                f"<details>"
                f"<summary><b>{utils.escape_html(self.strings['sec_exif'].format(count=len(exif)))}</b></summary>"
                f"<table bordered>{self._table_rows(exif_items)}</table>"
                f"</details>"
            )
        elif basic["is_compressed"]:
            blocks.append(f"<p>{self.strings['compressed_hint']}</p>")
        else:
            blocks.append(f"<p>{self.strings['no_exif']}</p>")

        return "\n".join(blocks)

    @loader.command(aliases=["pmeta", "exif", "meta"])
    async def photometacmd(self, message: Message):
        """[-j] (reply to photo/file) — extract full image metadata"""
        raw_arg = (utils.get_args_raw(message) or "").strip().lower()
        as_json = raw_arg in ("-j", "--json", "json")
        prefix = self.get_prefix()

        target = message
        if not (message.photo or message.document):
            if message.is_reply:
                reply = await message.get_reply_message()
                if reply and (reply.photo or reply.document):
                    target = reply
                else:
                    target = None
            else:
                target = None

        if target is None:
            await utils.answer(
                message,
                self.strings["no_media"].format(prefix=utils.escape_html(prefix)),
            )
            return

        is_compressed = bool(target.photo and not target.document)
        file_name = None
        if target.document:
            for attr in getattr(target.document, "attributes", []) or []:
                fname = getattr(attr, "file_name", None)
                if fname:
                    file_name = fname
                    break
        mime_type = utils.mime_type(target)

        status = await utils.answer(message, self.strings["reading"])

        try:
            data_bytes = await target.download_media(bytes)
            if not isinstance(data_bytes, (bytes, bytearray)):
                raise ValueError("Empty media payload")
            meta = await utils.run_sync(
                _extract_metadata,
                bytes(data_bytes),
                file_name,
                mime_type,
                is_compressed,
            )
        except Exception as exc:
            logger.debug("PhotoMeta failed to parse image: %s", exc, exc_info=True)
            await utils.answer(
                status,
                self.strings["unsupported"].format(err=utils.escape_html(str(exc))),
            )
            return

        if as_json:
            payload = json.dumps(meta, ensure_ascii=False, indent=2).encode("utf-8")
            bio = io.BytesIO(payload)
            bio.name = f"{(file_name or 'photo').rsplit('.', 1)[0]}_meta.json"
            await utils.answer_file(
                status,
                bio,
                caption=self.strings["json_caption"].format(
                    name=utils.escape_html(file_name or "photo")
                ),
            )
            return

        rich_html = self._build_rich_report(meta)
        await utils.answer(status, rich_html, rich=True)
