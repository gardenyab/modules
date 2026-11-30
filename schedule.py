# meta developer: @pixelazer_modules
# meta banner: https://raw.githubusercontent.com/gardenyab/modules/refs/heads/main/assets/pixelazer_m_schedule.png
# scope: heroku_min 2.0.0
# scope: inline

__version__ = (1, 1, 0)

from datetime import datetime, timedelta, timezone
import inspect
import json
import logging
import urllib.request
import uuid

from herokutl.tl.types import Message

from heroku import loader, utils
from heroku.inline.types import InlineQuery

logger = logging.getLogger(__name__)

_WEEKDAYS_RU = {
    1: "Понедельник",
    2: "Вторник",
    3: "Среда",
    4: "Четверг",
    5: "Пятница",
    6: "Суббота",
    7: "Воскресенье",
}

_WEEKDAYS_EN = {
    1: "Monday",
    2: "Tuesday",
    3: "Wednesday",
    4: "Thursday",
    5: "Friday",
    6: "Saturday",
    7: "Sunday",
}

_DAY_ALIASES = {
    "1": 1,
    "пн": 1,
    "пон": 1,
    "понедельник": 1,
    "mon": 1,
    "monday": 1,
    "2": 2,
    "вт": 2,
    "вторник": 2,
    "tue": 2,
    "tuesday": 2,
    "3": 3,
    "ср": 3,
    "среда": 3,
    "среду": 3,
    "wed": 3,
    "wednesday": 3,
    "4": 4,
    "чт": 4,
    "четверг": 4,
    "thu": 4,
    "thursday": 4,
    "5": 5,
    "пт": 5,
    "пятница": 5,
    "пятницу": 5,
    "fri": 5,
    "friday": 5,
    "6": 6,
    "сб": 6,
    "суббота": 6,
    "субботу": 6,
    "sat": 6,
    "saturday": 6,
    "7": 7,
    "вс": 7,
    "воскресенье": 7,
    "sun": 7,
    "sunday": 7,
}


def _parse_hhmm(value: str | None, fallback: int = 8 * 60) -> int:
    if not value or ":" not in value:
        return fallback
    try:
        hours_str, mins_str = value.split(":", 1)
        return int(hours_str) * 60 + int(mins_str)
    except (TypeError, ValueError):
        return fallback


def _parse_valid_hhmm(value: str | None) -> str | None:
    if not value or ":" not in value:
        return None
    try:
        hours_str, mins_str = value.strip().split(":", 1)
        hours = int(hours_str)
        mins = int(mins_str)
    except (TypeError, ValueError):
        return None
    if not (0 <= hours <= 23 and 0 <= mins <= 59):
        return None
    return f"{hours:02d}:{mins:02d}"


def _default_preset() -> dict:
    return {
        "settings": {
            "globalStartTime": "08:00",
            "lessonDurationMin": 45,
            "breakDurationMin": 5,
        },
        "subjects": [],
        "days": [
            {
                "dayOfWeek": dow,
                "useGlobalTime": True,
                "dayOff": dow in (6, 7),
                "startTime": None,
                "lessonDurationMin": None,
                "breakDurationMin": None,
                "lessons": [],
            }
            for dow in range(1, 8)
        ],
    }


def _fmt_hhmm(total_minutes: int) -> str:
    total_minutes %= 24 * 60
    return f"{total_minutes // 60:02d}:{total_minutes % 60:02d}"


def _safe_int(value, fallback: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


def _plural_ru(count: int, one: str, few: str, many: str) -> str:
    mod10 = count % 10
    mod100 = count % 100
    if mod10 == 1 and mod100 != 11:
        return one
    if 2 <= mod10 <= 4 and not (12 <= mod100 <= 14):
        return few
    return many


def _fetch_url_text(url: str) -> str:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Heroku-Schedule/1.0"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.read().decode("utf-8")


@loader.tds
class ScheduleMod(loader.Module):
    """View and manage school/college schedule (manual editing or SchoolTools JSON presets)."""

    strings = {
        "name": "Schedule",
        "_cfg_tz_offset": "UTC timezone offset in hours (e.g. 2 or 3)",
        "_cfg_show_notes": "Show subject/lesson notes (room, teacher, etc.)",
        "_cfg_show_day_off": "Show days marked as dayOff in week view",
        "_cfg_lesson_word": "Word used for lesson count in summary",
        "_cfg_highlight_current": "Highlight current lesson (or next one during a break) in the table",
        "_ihandle_doc_sched": "Today's schedule (add a space after sched: @bot sched )",
        "no_preset": (
            "❌ Schedule is empty.\n"
            "Add lessons with <code>.schedadd</code> or import a preset with <code>.schedimport</code>."
        ),
        "import_usage": (
            "❌ Reply to a <code>.json</code> preset file (or JSON text), "
            "or pass a direct URL: <code>.schedimport &lt;url&gt;</code>"
        ),
        "import_error": "❌ Failed to import preset: <code>{err}</code>",
        "import_invalid": "❌ Invalid preset format (expected SchoolTools JSON with 'subjects' and 'days').",
        "imported": (
            "✅ Preset imported!\n"
            "📚 Subjects: <b>{subjects}</b>\n"
            "📅 Study days: <b>{days}</b>\n"
            "🕐 Lessons total: <b>{lessons}</b>"
        ),
        "cleared": "🗑 Schedule cleared.",
        "today": "Today",
        "tomorrow": "Tomorrow",
        "yesterday": "Yesterday",
        "day_off": "Day off 🎉",
        "no_lessons": "No lessons 🎉",
        "bad_day": "❌ Unknown day: <code>{arg}</code>. Use today, tomorrow, week, or weekday (mon..sun).",
        "bad_day_short": "❌ Unknown day: <code>{arg}</code>. Use today, tomorrow, or weekday (mon..sun).",
        "bad_lesson_idx": "❌ Lesson <b>#{idx}</b> not found on <b>{day}</b>.",
        "bad_time": "❌ Invalid time: <code>{val}</code>. Expected <code>HH:MM</code> (e.g. <code>08:30</code>).",
        "bad_int": "❌ Invalid number: <code>{val}</code>.",
        "add_usage": "❌ Usage: <code>.schedadd &lt;day&gt; &lt;subject&gt; [| note]</code>",
        "added_lesson": "✅ Added lesson <b>#{idx} {subject}</b> to <b>{day}</b>.",
        "del_usage": "❌ Usage: <code>.scheddel &lt;day&gt; &lt;lesson_number&gt;</code>",
        "deleted_lesson": "🗑 Removed lesson <b>#{idx} {subject}</b> from <b>{day}</b>.",
        "edit_usage": (
            "❌ Usage: <code>.schededit &lt;day&gt; &lt;number&gt; &lt;field&gt; &lt;value&gt;</code>\n"
            "Fields: <code>subject</code>, <code>note</code> (<code>-</code> to clear), "
            "<code>time</code> (<code>HH:MM-HH:MM</code> / <code>HH:MM</code> / <code>auto</code>), "
            "<code>break</code> (minutes / <code>auto</code>)"
        ),
        "edited_lesson": "✅ Updated lesson <b>#{idx}</b> on <b>{day}</b>.",
        "move_usage": "❌ Usage: <code>.schedmove &lt;day&gt; &lt;from&gt; &lt;to&gt;</code>",
        "moved_lesson": "✅ Moved lesson <b>{subject}</b> on <b>{day}</b>: <b>#{from_idx}</b> → <b>#{to_idx}</b>.",
        "day_usage": (
            "❌ Usage: <code>.schedday &lt;day&gt; &lt;off|on|clear|start|dur|break&gt; [value]</code>"
        ),
        "day_updated": "✅ Updated settings for <b>{day}</b>.",
        "time_info": (
            "🕐 <b>Global bell settings</b>\n"
            "• Start: <code>{start}</code>\n"
            "• Lesson duration: <b>{dur}</b> min\n"
            "• Default break: <b>{brk}</b> min\n\n"
            "Usage: <code>.schedtime start 08:30</code>, <code>.schedtime dur 45</code>, "
            "<code>.schedtime break 10</code> or <code>.schedtime 08:00 45 5</code>"
        ),
        "time_updated": (
            "✅ Global bell settings updated:\n"
            "• Start: <code>{start}</code>\n"
            "• Lesson duration: <b>{dur}</b> min\n"
            "• Default break: <b>{brk}</b> min"
        ),
        "inline_no_preset": "Schedule is empty",
        "week_title": "📆 <b>Week schedule</b>",
    }

    strings_ru = {
        "_cls_doc": "Просмотр и управление расписанием (редактирование командами или импорт пресета SchoolTools .json).",
        "_cfg_tz_offset": "Часовой пояс (смещение от UTC в часах, например 2 или 3)",
        "_cfg_show_notes": "Показывать заметки к предметам/урокам (кабинет, этаж и т.д.)",
        "_cfg_show_day_off": "Показывать выходные дни (dayOff) в просмотре недели",
        "_cfg_lesson_word": "Слово для подсчёта занятий в заголовке (урок / пара)",
        "_cfg_highlight_current": "Подсвечивать текущий урок (или следующий на перемене) в таблице",
        "_ihandle_doc_sched": "Расписание на сегодня (поставьте пробел после sched: @bot sched )",
        "_cmd_doc_sched": "Показать расписание: .sched [сегодня|завтра|неделя|пн..вс]",
        "_cmd_doc_today": "Расписание на сегодня",
        "_cmd_doc_tomorrow": "Расписание на завтра",
        "_cmd_doc_week": "Расписание на всю неделю",
        "_cmd_doc_schedimport": "Импортировать пресет SchoolTools (.json) из ответа на файл/текст или по URL",
        "_cmd_doc_schedclear": "Очистить сохранённое расписание",
        "_cmd_doc_schedadd": "Добавить урок: .schedadd <день> <предмет> [| заметка]",
        "_cmd_doc_scheddel": "Удалить урок: .scheddel <день> <номер>",
        "_cmd_doc_schededit": "Изменить урок: .schededit <день> <номер> <поле> <значение>",
        "_cmd_doc_schedmove": "Переместить урок: .schedmove <день> <откуда> <куда>",
        "_cmd_doc_schedday": "Настроить день: .schedday <день> <off|on|clear|start|dur|break> [значение]",
        "_cmd_doc_schedtime": "Глобальные настройки звонков: .schedtime [start ЧЧ:ММ | dur МИН | break МИН]",
        "no_preset": (
            "❌ Расписание пока пустое.\n"
            "Добавьте уроки командой <code>.schedadd</code> или импортируйте пресет через <code>.schedimport</code>."
        ),
        "import_usage": (
            "❌ Ответьте на <code>.json</code> файл (или текст с JSON), "
            "либо укажите ссылку: <code>.schedimport &lt;url&gt;</code>"
        ),
        "import_error": "❌ Ошибка импорта пресета: <code>{err}</code>",
        "import_invalid": "❌ Неверный формат пресета (ожидается JSON от SchoolTools с полями 'subjects' и 'days').",
        "imported": (
            "✅ Пресет импортирован!\n"
            "📚 Предметов: <b>{subjects}</b>\n"
            "📅 Учебных дней: <b>{days}</b>\n"
            "🕐 Всего занятий: <b>{lessons}</b>"
        ),
        "cleared": "🗑 Расписание очищено.",
        "today": "Сегодня",
        "tomorrow": "Завтра",
        "yesterday": "Вчера",
        "day_off": "Выходной 🎉",
        "no_lessons": "Занятий нет 🎉",
        "bad_day": "❌ Неизвестный день: <code>{arg}</code>. Укажите: сегодня, завтра, неделя или день недели (пн..вс).",
        "bad_day_short": "❌ Неизвестный день: <code>{arg}</code>. Укажите: сегодня, завтра или день недели (пн..вс).",
        "bad_lesson_idx": "❌ Урок <b>#{idx}</b> не найден в дне <b>{day}</b>.",
        "bad_time": "❌ Неверное время: <code>{val}</code>. Ожидается <code>ЧЧ:ММ</code> (например <code>08:30</code>).",
        "bad_int": "❌ Неверное число: <code>{val}</code>.",
        "add_usage": "❌ Использование: <code>.schedadd &lt;день&gt; &lt;предмет&gt; [| заметка]</code>",
        "added_lesson": "✅ Урок <b>#{idx} {subject}</b> добавлен в <b>{day}</b>.",
        "del_usage": "❌ Использование: <code>.scheddel &lt;день&gt; &lt;номер&gt;</code>",
        "deleted_lesson": "🗑 Урок <b>#{idx} {subject}</b> удалён из <b>{day}</b>.",
        "edit_usage": (
            "❌ Использование: <code>.schededit &lt;день&gt; &lt;номер&gt; &lt;поле&gt; &lt;значение&gt;</code>\n"
            "Поля: <code>subject</code>/<code>предмет</code>, <code>note</code>/<code>заметка</code> (<code>-</code> чтобы очистить), "
            "<code>time</code>/<code>время</code> (<code>ЧЧ:ММ-ЧЧ:ММ</code> / <code>ЧЧ:ММ</code> / <code>auto</code>), "
            "<code>break</code>/<code>перемена</code> (минуты / <code>auto</code>)"
        ),
        "edited_lesson": "✅ Урок <b>#{idx}</b> в дне <b>{day}</b> обновлён.",
        "move_usage": "❌ Использование: <code>.schedmove &lt;день&gt; &lt;откуда&gt; &lt;куда&gt;</code>",
        "moved_lesson": "✅ Урок <b>{subject}</b> в дне <b>{day}</b> перемещён: <b>#{from_idx}</b> → <b>#{to_idx}</b>.",
        "day_usage": (
            "❌ Использование: <code>.schedday &lt;день&gt; &lt;off|on|clear|start|dur|break&gt; [значение]</code>"
        ),
        "day_updated": "✅ Настройки дня <b>{day}</b> обновлены.",
        "time_info": (
            "🕐 <b>Глобальные настройки звонков</b>\n"
            "• Начало: <code>{start}</code>\n"
            "• Длительность урока: <b>{dur}</b> мин\n"
            "• Перемена по умолчанию: <b>{brk}</b> мин\n\n"
            "Использование: <code>.schedtime start 08:30</code>, <code>.schedtime dur 45</code>, "
            "<code>.schedtime break 10</code> или <code>.schedtime 08:00 45 5</code>"
        ),
        "time_updated": (
            "✅ Глобальные настройки звонков обновлены:\n"
            "• Начало: <code>{start}</code>\n"
            "• Длительность урока: <b>{dur}</b> мин\n"
            "• Перемена по умолчанию: <b>{brk}</b> мин"
        ),
        "inline_no_preset": "Расписание пустое",
        "week_title": "📆 <b>Расписание на неделю</b>",
    }

    def __init__(self):
        self.config = loader.ModuleConfig(
            loader.ConfigValue(
                "tz_offset",
                2,
                lambda: self.strings["_cfg_tz_offset"],
                validator=loader.validators.Integer(minimum=-12, maximum=14),
            ),
            loader.ConfigValue(
                "show_notes",
                True,
                lambda: self.strings["_cfg_show_notes"],
                validator=loader.validators.Boolean(),
            ),
            loader.ConfigValue(
                "show_day_off",
                False,
                lambda: self.strings["_cfg_show_day_off"],
                validator=loader.validators.Boolean(),
            ),
            loader.ConfigValue(
                "lesson_word",
                "урок",
                lambda: self.strings["_cfg_lesson_word"],
                validator=loader.validators.Choice(["урок", "пара"]),
            ),
            loader.ConfigValue(
                "highlight_current",
                True,
                lambda: self.strings["_cfg_highlight_current"],
                validator=loader.validators.Boolean(),
            ),
        )

    def _now(self) -> datetime:
        tz = timezone(timedelta(hours=self.config["tz_offset"]))
        return datetime.now(tz)

    def _is_ru(self) -> bool:
        return self.strings["today"] == "Сегодня"

    def _format_count(self, count: int) -> str:
        word = self.config["lesson_word"]
        if self._is_ru():
            if word == "пара":
                label = _plural_ru(count, "пара", "пары", "пар")
            else:
                label = _plural_ru(count, "урок", "урока", "уроков")
        else:
            if word == "пара":
                label = "pair" if count == 1 else "pairs"
            else:
                label = "lesson" if count == 1 else "lessons"
        return f"{count} {label}"

    def _prefix_for_offset(self, offset: int) -> str | None:
        if offset == 0:
            return self.strings["today"]
        if offset == 1:
            return self.strings["tomorrow"]
        if offset == -1:
            return self.strings["yesterday"]
        return None

    def _ensure_preset(self) -> dict:
        preset = self.get("preset")
        if not isinstance(preset, dict):
            preset = _default_preset()
        preset.setdefault("settings", {})
        preset["settings"].setdefault("globalStartTime", "08:00")
        preset["settings"].setdefault("lessonDurationMin", 45)
        preset["settings"].setdefault("breakDurationMin", 5)
        preset.setdefault("subjects", [])
        preset.setdefault("days", [])
        return preset

    def _get_or_create_day(self, preset: dict, dow: int) -> dict:
        days = preset.setdefault("days", [])
        for day in days:
            if day.get("dayOfWeek") == dow:
                day.setdefault("lessons", [])
                return day
        day = {
            "dayOfWeek": dow,
            "useGlobalTime": True,
            "dayOff": False,
            "startTime": None,
            "lessonDurationMin": None,
            "breakDurationMin": None,
            "lessons": [],
        }
        days.append(day)
        return day

    def _find_or_create_subject(self, preset: dict, name: str) -> str:
        clean = name.strip()
        lower = clean.lower()
        subjects = preset.setdefault("subjects", [])
        for subj in subjects:
            if (subj.get("name") or "").strip().lower() == lower and subj.get("id"):
                return subj["id"]
        subj_id = str(uuid.uuid4())
        subjects.append({"id": subj_id, "name": clean, "note": ""})
        return subj_id

    def _lesson_subject_name(self, preset: dict, lesson: dict) -> str:
        subjects = {s["id"]: s for s in preset.get("subjects", []) if "id" in s}
        subj = subjects.get(lesson.get("subjectId") or "", {})
        return subj.get("name") or lesson.get("note") or "—"

    def _day_label(self, dow: int) -> str:
        names = _WEEKDAYS_RU if self._is_ru() else _WEEKDAYS_EN
        return names.get(dow, str(dow))

    def _resolve_dow(self, arg: str) -> int | None:
        key = arg.strip().lower()
        now = self._now()
        if key in ("today", "сегодня", "с", "0"):
            return now.isoweekday()
        if key in ("tomorrow", "завтра", "з", "+1"):
            return (now + timedelta(days=1)).isoweekday()
        if key in ("yesterday", "вчера", "-1"):
            return (now - timedelta(days=1)).isoweekday()
        if key in ("послезавтра", "+2"):
            return (now + timedelta(days=2)).isoweekday()
        return _DAY_ALIASES.get(key)

    def _collect_day_entries(
        self,
        preset: dict,
        day_of_week: int,
        target_date: datetime | None = None,
        prefix_label: str | None = None,
    ) -> tuple[str, str | None, list[tuple[int, str, str, str, int, int]]]:
        settings = preset.get("settings") or {}
        subjects = {s["id"]: s for s in preset.get("subjects", []) if "id" in s}
        days_map = {d["dayOfWeek"]: d for d in preset.get("days", []) if "dayOfWeek" in d}
        day_data = days_map.get(day_of_week, {})

        weekday_names = _WEEKDAYS_RU if self._is_ru() else _WEEKDAYS_EN
        weekday_name = weekday_names.get(day_of_week, str(day_of_week))

        title_parts = []
        if prefix_label:
            title_parts.append(prefix_label)
        if target_date is not None:
            title_parts.append(f"{weekday_name}, {target_date.strftime('%d.%m')}")
        else:
            title_parts.append(weekday_name)
        title = " · ".join(title_parts)

        lessons = day_data.get("lessons") or []
        if day_data.get("dayOff") or not lessons:
            empty_msg = self.strings["day_off"] if day_data.get("dayOff") else self.strings["no_lessons"]
            return title, empty_msg, []

        use_global = day_data.get("useGlobalTime", True)
        global_start = settings.get("globalStartTime", "08:00")
        global_dur = settings.get("lessonDurationMin", 45)
        global_break = settings.get("breakDurationMin", 5)

        start_str = global_start if use_global or not day_data.get("startTime") else day_data["startTime"]
        lesson_dur = (
            _safe_int(global_dur, 45)
            if use_global or day_data.get("lessonDurationMin") is None
            else _safe_int(day_data["lessonDurationMin"], _safe_int(global_dur, 45))
        )
        default_break = (
            _safe_int(global_break, 5)
            if use_global or day_data.get("breakDurationMin") is None
            else _safe_int(day_data["breakDurationMin"], _safe_int(global_break, 5))
        )

        show_notes = self.config["show_notes"]
        cursor_min = _parse_hhmm(start_str)
        entries = []

        for idx, lesson in enumerate(lessons, start=1):
            if not isinstance(lesson, dict):
                continue
            cur_start = (
                _parse_hhmm(lesson["startTime"], cursor_min)
                if lesson.get("startTime")
                else cursor_min
            )
            cur_end = (
                _parse_hhmm(lesson["endTime"], cur_start + lesson_dur)
                if lesson.get("endTime")
                else cur_start + lesson_dur
            )
            break_after = lesson.get("breakAfterMin")
            if break_after is None:
                break_after = default_break
            cursor_min = cur_end + _safe_int(break_after, default_break)

            subject = subjects.get(lesson.get("subjectId") or "", {})
            subject_name = subject.get("name") or lesson.get("note") or "—"

            notes_str = ""
            if show_notes:
                notes = []
                if subject.get("note"):
                    notes.append(subject["note"].strip())
                if lesson.get("note") and lesson["note"].strip() != subject_name:
                    notes.append(lesson["note"].strip())
                notes_str = " · ".join(notes)

            time_str = f"{_fmt_hhmm(cur_start)}–{_fmt_hhmm(cur_end)}"
            entries.append((idx, time_str, subject_name, notes_str, cur_start, cur_end))

        return title, None, entries

    def _build_day_html(
        self,
        preset: dict,
        day_of_week: int,
        target_date: datetime | None = None,
        prefix_label: str | None = None,
        opened: bool = True,
    ) -> str:
        title, empty_msg, entries = self._collect_day_entries(
            preset,
            day_of_week,
            target_date=target_date,
            prefix_label=prefix_label,
        )
        open_attr = " open" if opened else ""

        if empty_msg is not None:
            return (
                f"<details{open_attr}>"
                f"<summary><b>{utils.escape_html(title)}</b> · {utils.escape_html(empty_msg)}</summary>"
                f"{utils.escape_html(empty_msg)}"
                f"</details>"
            )

        now = self._now()
        highlight_idx = None
        if (
            self.config["highlight_current"]
            and target_date is not None
            and target_date.date() == now.date()
        ):
            now_min = now.hour * 60 + now.minute
            for idx, _, _, _, _, cur_end in entries:
                if now_min < cur_end:
                    highlight_idx = idx
                    break

        rows = []
        for idx, time_str, subject_name, notes_str, _, _ in entries:
            details_html = f"<b>{utils.escape_html(subject_name)}</b>"
            if notes_str:
                details_html += f"\n<i>{utils.escape_html(notes_str)}</i>"

            cell_tag = "th" if idx == highlight_idx else "td"
            rows.append(
                "<tr>"
                f'<th align="center" valign="middle">{idx}</th>'
                f'<{cell_tag} align="left" valign="middle">{time_str}</{cell_tag}>'
                f'<{cell_tag} align="left" valign="middle">{details_html}</{cell_tag}>'
                "</tr>"
            )

        count_label = self._format_count(len(entries))
        return (
            f"<details{open_attr}>"
            f"<summary><b>{utils.escape_html(title)}</b> · {utils.escape_html(count_label)}</summary>"
            f"<table bordered>{''.join(rows)}</table>"
            "</details>"
        )

    def _build_day_inline_html(
        self,
        preset: dict,
        day_of_week: int,
        target_date: datetime | None = None,
        prefix_label: str | None = None,
    ) -> str:
        title, empty_msg, entries = self._collect_day_entries(
            preset,
            day_of_week,
            target_date=target_date,
            prefix_label=prefix_label,
        )
        if empty_msg is not None:
            return (
                f"📅 <b>{utils.escape_html(title)}</b>\n\n"
                f"{utils.escape_html(empty_msg)}"
            )

        count_label = self._format_count(len(entries))
        lines = [f"📅 <b>{utils.escape_html(title)}</b> · <i>{utils.escape_html(count_label)}</i>", ""]
        for idx, time_str, subject_name, notes_str, _, _ in entries:
            lines.append(
                f"<b>{idx}.</b> <code>{time_str}</code> — <b>{utils.escape_html(subject_name)}</b>"
            )
            if notes_str:
                lines.append(f"    <i>{utils.escape_html(notes_str)}</i>")
        return "\n".join(lines)

    def _build_week_inline_html(self, preset: dict) -> str:
        now = self._now()
        today_dow = now.isoweekday()
        monday = now - timedelta(days=today_dow - 1)
        days_map = {d["dayOfWeek"]: d for d in preset.get("days", []) if "dayOfWeek" in d}
        show_day_off = self.config["show_day_off"]
        weekday_names = _WEEKDAYS_RU if self._is_ru() else _WEEKDAYS_EN
        subjects = {s["id"]: s for s in preset.get("subjects", []) if "id" in s}

        sections = [self.strings["week_title"]]
        for dow in range(1, 8):
            day_data = days_map.get(dow, {})
            if day_data.get("dayOff") and not show_day_off:
                continue
            target_date = monday + timedelta(days=dow - 1)
            day_name = weekday_names.get(dow, str(dow))
            marker = "👉 " if dow == today_dow else ""
            header = f"{marker}<b>{utils.escape_html(day_name)}, {target_date.strftime('%d.%m')}</b>"

            lessons = day_data.get("lessons") or []
            if day_data.get("dayOff") or not lessons:
                empty_msg = self.strings["day_off"] if day_data.get("dayOff") else self.strings["no_lessons"]
                sections.append(f"\n{header} — <i>{utils.escape_html(empty_msg)}</i>")
                continue

            names = []
            for idx, lesson in enumerate(lessons, start=1):
                subj = subjects.get(lesson.get("subjectId") or "", {})
                sname = subj.get("name") or lesson.get("note") or "—"
                names.append(f"{idx}. {utils.escape_html(sname)}")
            sections.append(f"\n{header} ({utils.escape_html(self._format_count(len(lessons)))})\n" + "\n".join(names))

        return "\n".join(sections)

    async def _send_day(
        self,
        message: Message,
        preset: dict,
        day_of_week: int,
        target_date: datetime | None = None,
        prefix_label: str | None = None,
    ):
        html = self._build_day_html(
            preset,
            day_of_week,
            target_date=target_date,
            prefix_label=prefix_label,
            opened=True,
        )
        await utils.answer(message, html, rich=True)

    async def _send_week(self, message: Message, preset: dict):
        now = self._now()
        today_dow = now.isoweekday()
        monday = now - timedelta(days=today_dow - 1)
        days_map = {d["dayOfWeek"]: d for d in preset.get("days", []) if "dayOfWeek" in d}
        show_day_off = self.config["show_day_off"]

        blocks = []
        for dow in range(1, 8):
            day_data = days_map.get(dow, {})
            if day_data.get("dayOff") and not show_day_off:
                continue
            target_date = monday + timedelta(days=dow - 1)
            prefix = None
            if dow == today_dow:
                prefix = self.strings["today"]
            elif dow == (today_dow % 7) + 1:
                prefix = self.strings["tomorrow"]

            blocks.append(
                self._build_day_html(
                    preset,
                    dow,
                    target_date=target_date,
                    prefix_label=prefix,
                    opened=(dow == today_dow),
                )
            )

        if not blocks:
            blocks.append(self._build_day_html(preset, today_dow, target_date=now, opened=True))

        await utils.answer(message, "\n".join(blocks), rich=True)

    @loader.command(alias="sc")
    async def schedcmd(self, message: Message):
        """Show schedule: .sched [today|tomorrow|week|mon..sun]"""
        preset = self.get("preset")
        if not preset:
            await utils.answer(message, self.strings["no_preset"])
            return

        arg = (utils.get_args_raw(message) or "").strip().lower()
        now = self._now()

        if not arg or arg in ("today", "сегодня", "с", "0"):
            await self._send_day(
                message,
                preset,
                now.isoweekday(),
                target_date=now,
                prefix_label=self.strings["today"],
            )
            return

        if arg in ("tomorrow", "завтра", "з", "+1"):
            target = now + timedelta(days=1)
            await self._send_day(
                message,
                preset,
                target.isoweekday(),
                target_date=target,
                prefix_label=self.strings["tomorrow"],
            )
            return

        if arg in ("yesterday", "вчера", "-1"):
            target = now - timedelta(days=1)
            await self._send_day(
                message,
                preset,
                target.isoweekday(),
                target_date=target,
                prefix_label=self.strings["yesterday"],
            )
            return

        if arg in ("послезавтра", "+2"):
            target = now + timedelta(days=2)
            await self._send_day(message, preset, target.isoweekday(), target_date=target)
            return

        if arg in ("week", "неделя", "н", "all", "вся"):
            await self._send_week(message, preset)
            return

        if arg in _DAY_ALIASES:
            dow = _DAY_ALIASES[arg]
            delta = (dow - now.isoweekday()) % 7
            target = now + timedelta(days=delta)
            prefix = self.strings["today"] if delta == 0 else (self.strings["tomorrow"] if delta == 1 else None)
            await self._send_day(message, preset, dow, target_date=target, prefix_label=prefix)
            return

        await utils.answer(
            message,
            self.strings["bad_day"].format(arg=utils.escape_html(arg)),
        )

    @loader.command(alias="td")
    async def todaycmd(self, message: Message):
        """Show today's schedule"""
        preset = self.get("preset")
        if not preset:
            await utils.answer(message, self.strings["no_preset"])
            return
        now = self._now()
        await self._send_day(
            message,
            preset,
            now.isoweekday(),
            target_date=now,
            prefix_label=self.strings["today"],
        )

    @loader.command(alias="tm")
    async def tomorrowcmd(self, message: Message):
        """Show tomorrow's schedule"""
        preset = self.get("preset")
        if not preset:
            await utils.answer(message, self.strings["no_preset"])
            return
        target = self._now() + timedelta(days=1)
        await self._send_day(
            message,
            preset,
            target.isoweekday(),
            target_date=target,
            prefix_label=self.strings["tomorrow"],
        )

    @loader.command(alias="wk")
    async def weekcmd(self, message: Message):
        """Show full week schedule"""
        preset = self.get("preset")
        if not preset:
            await utils.answer(message, self.strings["no_preset"])
            return
        await self._send_week(message, preset)

    @loader.command(alias="si")
    async def schedimportcmd(self, message: Message):
        """Import SchoolTools JSON preset from replied file/text or URL"""
        raw_arg = (utils.get_args_raw(message) or "").strip()
        raw_json = None

        try:
            if message.is_reply:
                reply = await message.get_reply_message()
                if reply and reply.document:
                    data_bytes = await reply.download_media(bytes)
                    if isinstance(data_bytes, (bytes, bytearray)):
                        raw_json = data_bytes.decode("utf-8")
                elif reply and reply.raw_text:
                    raw_json = reply.raw_text.strip()
            elif raw_arg:
                if utils.is_url(raw_arg):
                    raw_json = await utils.run_sync(_fetch_url_text, raw_arg)
                else:
                    raw_json = raw_arg
        except Exception as exc:
            await utils.answer(
                message,
                self.strings["import_error"].format(err=utils.escape_html(str(exc))),
            )
            return

        if not raw_json:
            await utils.answer(message, self.strings["import_usage"])
            return

        try:
            preset = json.loads(raw_json)
        except json.JSONDecodeError as exc:
            await utils.answer(
                message,
                self.strings["import_error"].format(err=utils.escape_html(str(exc))),
            )
            return

        if (
            not isinstance(preset, dict)
            or not isinstance(preset.get("subjects"), list)
            or not isinstance(preset.get("days"), list)
            or not all(isinstance(s, dict) for s in preset["subjects"])
            or not all(isinstance(d, dict) for d in preset["days"])
        ):
            await utils.answer(message, self.strings["import_invalid"])
            return

        if not isinstance(preset.get("settings"), dict):
            preset["settings"] = _default_preset()["settings"]

        self.set("preset", preset)

        study_days = sum(
            1 for d in preset["days"] if not d.get("dayOff") and d.get("lessons")
        )
        total_lessons = sum(
            len(d.get("lessons") or [])
            for d in preset["days"]
            if not d.get("dayOff")
        )

        await utils.answer(
            message,
            self.strings["imported"].format(
                subjects=len(preset["subjects"]),
                days=study_days,
                lessons=total_lessons,
            ),
        )

    @loader.command()
    async def schedclearcmd(self, message: Message):
        """Clear saved schedule preset"""
        self.set("preset", None)
        await utils.answer(message, self.strings["cleared"])

    @loader.command(alias="sadd")
    async def schedaddcmd(self, message: Message):
        """Add lesson: .schedadd <day> <subject> [| note]"""
        raw = (utils.get_args_raw(message) or "").strip()
        parts = raw.split(None, 1)
        if len(parts) < 2:
            await utils.answer(message, self.strings["add_usage"])
            return

        day_arg, rest = parts[0], parts[1].strip()
        dow = self._resolve_dow(day_arg)
        if dow is None:
            await utils.answer(
                message,
                self.strings["bad_day_short"].format(arg=utils.escape_html(day_arg)),
            )
            return

        if "|" in rest:
            subj_name, note = (p.strip() for p in rest.split("|", 1))
        else:
            subj_name, note = rest, ""

        if not subj_name:
            await utils.answer(message, self.strings["add_usage"])
            return

        preset = self._ensure_preset()
        day = self._get_or_create_day(preset, dow)
        day["dayOff"] = False
        subj_id = self._find_or_create_subject(preset, subj_name)
        day["lessons"].append(
            {
                "id": str(uuid.uuid4()),
                "subjectId": subj_id,
                "startTime": None,
                "endTime": None,
                "breakAfterMin": None,
                "note": note,
                "isTextBlock": False,
            }
        )
        self.set("preset", preset)

        await utils.answer(
            message,
            self.strings["added_lesson"].format(
                idx=len(day["lessons"]),
                subject=utils.escape_html(subj_name),
                day=utils.escape_html(self._day_label(dow)),
            ),
        )

    @loader.command(alias="sdel")
    async def scheddelcmd(self, message: Message):
        """Remove lesson: .scheddel <day> <number>"""
        args = utils.get_args(message)
        if len(args) < 2:
            await utils.answer(message, self.strings["del_usage"])
            return

        dow = self._resolve_dow(args[0])
        if dow is None:
            await utils.answer(
                message,
                self.strings["bad_day_short"].format(arg=utils.escape_html(args[0])),
            )
            return

        try:
            idx = int(args[1])
        except ValueError:
            await utils.answer(
                message,
                self.strings["bad_int"].format(val=utils.escape_html(args[1])),
            )
            return

        preset = self._ensure_preset()
        day = self._get_or_create_day(preset, dow)
        lessons = day["lessons"]
        day_name = self._day_label(dow)
        if idx < 1 or idx > len(lessons):
            await utils.answer(
                message,
                self.strings["bad_lesson_idx"].format(
                    idx=idx,
                    day=utils.escape_html(day_name),
                ),
            )
            return

        removed = lessons.pop(idx - 1)
        subj_name = self._lesson_subject_name(preset, removed)
        self.set("preset", preset)

        await utils.answer(
            message,
            self.strings["deleted_lesson"].format(
                idx=idx,
                subject=utils.escape_html(subj_name),
                day=utils.escape_html(day_name),
            ),
        )

    @loader.command(alias="sedit")
    async def schededitcmd(self, message: Message):
        """Edit lesson: .schededit <day> <number> <field> <value>"""
        raw = (utils.get_args_raw(message) or "").strip()
        parts = raw.split(None, 3)
        if len(parts) < 3:
            await utils.answer(message, self.strings["edit_usage"])
            return

        day_arg, idx_arg, field_raw = parts[0], parts[1], parts[2]
        value = parts[3].strip() if len(parts) > 3 else ""

        dow = self._resolve_dow(day_arg)
        if dow is None:
            await utils.answer(
                message,
                self.strings["bad_day_short"].format(arg=utils.escape_html(day_arg)),
            )
            return

        try:
            idx = int(idx_arg)
        except ValueError:
            await utils.answer(
                message,
                self.strings["bad_int"].format(val=utils.escape_html(idx_arg)),
            )
            return

        preset = self._ensure_preset()
        day = self._get_or_create_day(preset, dow)
        lessons = day["lessons"]
        day_name = self._day_label(dow)
        if idx < 1 or idx > len(lessons):
            await utils.answer(
                message,
                self.strings["bad_lesson_idx"].format(
                    idx=idx,
                    day=utils.escape_html(day_name),
                ),
            )
            return

        lesson = lessons[idx - 1]
        field = field_raw.lower()

        if field in ("subject", "предмет"):
            if not value:
                await utils.answer(message, self.strings["edit_usage"])
                return
            lesson["subjectId"] = self._find_or_create_subject(preset, value)
        elif field in ("note", "заметка"):
            if value.lower() in ("-", "clear", "удалить", "нет", ""):
                lesson["note"] = ""
            else:
                lesson["note"] = value
        elif field in ("time", "время"):
            if value.lower() in ("auto", "авто", "-"):
                lesson["startTime"] = None
                lesson["endTime"] = None
            else:
                norm = value.replace("–", "-")
                if "-" in norm:
                    s_raw, e_raw = (p.strip() for p in norm.split("-", 1))
                    s_ok = _parse_valid_hhmm(s_raw)
                    e_ok = _parse_valid_hhmm(e_raw)
                    if not s_ok or not e_ok:
                        await utils.answer(
                            message,
                            self.strings["bad_time"].format(val=utils.escape_html(value)),
                        )
                        return
                    lesson["startTime"] = s_ok
                    lesson["endTime"] = e_ok
                else:
                    s_ok = _parse_valid_hhmm(norm)
                    if not s_ok:
                        await utils.answer(
                            message,
                            self.strings["bad_time"].format(val=utils.escape_html(value)),
                        )
                        return
                    lesson["startTime"] = s_ok
                    lesson["endTime"] = None
        elif field in ("break", "перемена"):
            if value.lower() in ("auto", "авто", "-"):
                lesson["breakAfterMin"] = None
            else:
                try:
                    brk = int(value)
                    if brk < 0:
                        raise ValueError
                except ValueError:
                    await utils.answer(
                        message,
                        self.strings["bad_int"].format(val=utils.escape_html(value)),
                    )
                    return
                lesson["breakAfterMin"] = brk
        else:
            await utils.answer(message, self.strings["edit_usage"])
            return

        self.set("preset", preset)
        await utils.answer(
            message,
            self.strings["edited_lesson"].format(
                idx=idx,
                day=utils.escape_html(day_name),
            ),
        )

    @loader.command(alias="smv")
    async def schedmovecmd(self, message: Message):
        """Move lesson: .schedmove <day> <from> <to>"""
        args = utils.get_args(message)
        if len(args) < 3:
            await utils.answer(message, self.strings["move_usage"])
            return

        dow = self._resolve_dow(args[0])
        if dow is None:
            await utils.answer(
                message,
                self.strings["bad_day_short"].format(arg=utils.escape_html(args[0])),
            )
            return

        try:
            from_idx = int(args[1])
            to_idx = int(args[2])
        except ValueError:
            await utils.answer(
                message,
                self.strings["bad_int"].format(val=utils.escape_html(f"{args[1]} {args[2]}")),
            )
            return

        preset = self._ensure_preset()
        day = self._get_or_create_day(preset, dow)
        lessons = day["lessons"]
        day_name = self._day_label(dow)
        if from_idx < 1 or from_idx > len(lessons):
            await utils.answer(
                message,
                self.strings["bad_lesson_idx"].format(idx=from_idx, day=utils.escape_html(day_name)),
            )
            return
        if to_idx < 1 or to_idx > len(lessons):
            await utils.answer(
                message,
                self.strings["bad_lesson_idx"].format(idx=to_idx, day=utils.escape_html(day_name)),
            )
            return

        item = lessons.pop(from_idx - 1)
        lessons.insert(to_idx - 1, item)
        subj_name = self._lesson_subject_name(preset, item)
        self.set("preset", preset)

        await utils.answer(
            message,
            self.strings["moved_lesson"].format(
                subject=utils.escape_html(subj_name),
                day=utils.escape_html(day_name),
                from_idx=from_idx,
                to_idx=to_idx,
            ),
        )

    @loader.command(alias="sday")
    async def scheddaycmd(self, message: Message):
        """Configure day: .schedday <day> <off|on|clear|start|dur|break> [value]"""
        args = utils.get_args(message)
        if len(args) < 2:
            await utils.answer(message, self.strings["day_usage"])
            return

        dow = self._resolve_dow(args[0])
        if dow is None:
            await utils.answer(
                message,
                self.strings["bad_day_short"].format(arg=utils.escape_html(args[0])),
            )
            return

        action = args[1].lower()
        val = args[2].strip() if len(args) > 2 else ""

        preset = self._ensure_preset()
        day = self._get_or_create_day(preset, dow)

        if action in ("off", "выходной"):
            day["dayOff"] = True
        elif action in ("on", "учебный"):
            day["dayOff"] = False
        elif action in ("clear", "очистить"):
            day["lessons"] = []
        elif action in ("start", "начало"):
            if not val:
                await utils.answer(message, self.strings["day_usage"])
                return
            if val.lower() in ("auto", "авто", "-"):
                day["startTime"] = None
            else:
                parsed = _parse_valid_hhmm(val)
                if not parsed:
                    await utils.answer(
                        message,
                        self.strings["bad_time"].format(val=utils.escape_html(val)),
                    )
                    return
                day["startTime"] = parsed
        elif action in ("dur", "урок"):
            if not val:
                await utils.answer(message, self.strings["day_usage"])
                return
            if val.lower() in ("auto", "авто", "-"):
                day["lessonDurationMin"] = None
            else:
                try:
                    dur = int(val)
                    if dur <= 0:
                        raise ValueError
                except ValueError:
                    await utils.answer(
                        message,
                        self.strings["bad_int"].format(val=utils.escape_html(val)),
                    )
                    return
                day["lessonDurationMin"] = dur
        elif action in ("break", "перемена"):
            if not val:
                await utils.answer(message, self.strings["day_usage"])
                return
            if val.lower() in ("auto", "авто", "-"):
                day["breakDurationMin"] = None
            else:
                try:
                    brk = int(val)
                    if brk < 0:
                        raise ValueError
                except ValueError:
                    await utils.answer(
                        message,
                        self.strings["bad_int"].format(val=utils.escape_html(val)),
                    )
                    return
                day["breakDurationMin"] = brk
        else:
            await utils.answer(message, self.strings["day_usage"])
            return

        day["useGlobalTime"] = (
            day.get("startTime") is None
            and day.get("lessonDurationMin") is None
            and day.get("breakDurationMin") is None
        )
        self.set("preset", preset)

        await utils.answer(
            message,
            self.strings["day_updated"].format(day=utils.escape_html(self._day_label(dow))),
        )

    @loader.command(alias="stime")
    async def schedtimecmd(self, message: Message):
        """Global bell settings: .schedtime [start HH:MM | dur MIN | break MIN]"""
        preset = self._ensure_preset()
        settings = preset["settings"]
        args = utils.get_args(message)

        if not args:
            await utils.answer(
                message,
                self.strings["time_info"].format(
                    start=utils.escape_html(str(settings.get("globalStartTime", "08:00"))),
                    dur=settings.get("lessonDurationMin", 45),
                    brk=settings.get("breakDurationMin", 5),
                ),
            )
            return

        if len(args) == 3 and ":" in args[0]:
            parsed = _parse_valid_hhmm(args[0])
            if not parsed:
                await utils.answer(
                    message,
                    self.strings["bad_time"].format(val=utils.escape_html(args[0])),
                )
                return
            try:
                dur = int(args[1])
                brk = int(args[2])
                if dur <= 0 or brk < 0:
                    raise ValueError
            except ValueError:
                await utils.answer(
                    message,
                    self.strings["bad_int"].format(val=utils.escape_html(f"{args[1]} {args[2]}")),
                )
                return
            settings["globalStartTime"] = parsed
            settings["lessonDurationMin"] = dur
            settings["breakDurationMin"] = brk
        else:
            i = 0
            updated = False
            while i < len(args):
                key = args[i].lower()
                if key in ("start", "начало") and i + 1 < len(args):
                    parsed = _parse_valid_hhmm(args[i + 1])
                    if not parsed:
                        await utils.answer(
                            message,
                            self.strings["bad_time"].format(val=utils.escape_html(args[i + 1])),
                        )
                        return
                    settings["globalStartTime"] = parsed
                    updated = True
                    i += 2
                elif key in ("dur", "урок") and i + 1 < len(args):
                    try:
                        dur = int(args[i + 1])
                        if dur <= 0:
                            raise ValueError
                    except ValueError:
                        await utils.answer(
                            message,
                            self.strings["bad_int"].format(val=utils.escape_html(args[i + 1])),
                        )
                        return
                    settings["lessonDurationMin"] = dur
                    updated = True
                    i += 2
                elif key in ("break", "перемена") and i + 1 < len(args):
                    try:
                        brk = int(args[i + 1])
                        if brk < 0:
                            raise ValueError
                    except ValueError:
                        await utils.answer(
                            message,
                            self.strings["bad_int"].format(val=utils.escape_html(args[i + 1])),
                        )
                        return
                    settings["breakDurationMin"] = brk
                    updated = True
                    i += 2
                else:
                    await utils.answer(
                        message,
                        self.strings["time_info"].format(
                            start=utils.escape_html(str(settings.get("globalStartTime", "08:00"))),
                            dur=settings.get("lessonDurationMin", 45),
                            brk=settings.get("breakDurationMin", 5),
                        ),
                    )
                    return

            if not updated:
                return

        self.set("preset", preset)
        await utils.answer(
            message,
            self.strings["time_updated"].format(
                start=utils.escape_html(str(settings.get("globalStartTime", "08:00"))),
                dur=settings.get("lessonDurationMin", 45),
                brk=settings.get("breakDurationMin", 5),
            ),
        )

    async def _make_inline_article(
        self,
        query: InlineQuery,
        item_id: str,
        title: str,
        rich_html: str,
        fallback_html: str,
    ):
        if hasattr(query, "rich_article"):
            try:
                res = query.rich_article(title, html=rich_html)
                if inspect.isawaitable(res):
                    res = await res
                if res is not None:
                    return res
            except Exception:
                logger.debug("rich_article failed, falling back to plain HTML", exc_info=True)

        return await query.builder.article(
            title=title,
            text=fallback_html,
            parse_mode="HTML",
            id=item_id,
        )

    @loader.inline_handler()
    async def sched_inline_handler(self, query: InlineQuery):
        """Show schedule for all study days (add a space after sched: @bot sched )"""
        preset = self.get("preset")
        if not preset:
            await query.answer(
                [
                    await query.builder.article(
                        title=self.strings["inline_no_preset"],
                        description=".schedimport",
                        text=self.strings["no_preset"],
                        parse_mode="HTML",
                        id="no_preset",
                    )
                ],
                cache_time=0,
                private=True,
            )
            return

        now = self._now()
        today_dow = now.isoweekday()
        days_map = {d["dayOfWeek"]: d for d in preset.get("days", []) if "dayOfWeek" in d}
        weekday_names = _WEEKDAYS_RU if self._is_ru() else _WEEKDAYS_EN
        arg = (query.args or "").strip().lower()

        if arg in _DAY_ALIASES:
            dows = [_DAY_ALIASES[arg]]
        else:
            dows = [
                ((today_dow - 1 + offset) % 7) + 1
                for offset in range(7)
            ]
            dows = [
                dow
                for dow in dows
                if not days_map.get(dow, {}).get("dayOff")
                and days_map.get(dow, {}).get("lessons")
            ]
            if not dows:
                dows = [today_dow]

        results = []
        for dow in dows:
            delta = (dow - today_dow) % 7
            target = now + timedelta(days=delta)
            prefix = self._prefix_for_offset(delta) if delta <= 1 else None
            day_name = weekday_names.get(dow, str(dow))
            title_parts = [prefix] if prefix else []
            title_parts.append(f"{day_name}, {target.strftime('%d.%m')}")
            title = " · ".join(title_parts)

            rich_html = self._build_day_html(
                preset,
                dow,
                target_date=target,
                prefix_label=prefix,
                opened=True,
            )
            fallback_html = self._build_day_inline_html(
                preset,
                dow,
                target_date=target,
                prefix_label=prefix,
            )
            results.append(
                await self._make_inline_article(
                    query,
                    f"day_{dow}",
                    title,
                    rich_html,
                    fallback_html,
                )
            )

        await query.answer(results, cache_time=0, private=True)
