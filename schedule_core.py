"""Логика разбора расписания без привязки к интерфейсу.

Используется окном main.py.
"""
from __future__ import annotations

import re
from pathlib import Path

from ocr_engine import group_entries_by_time, match_day

SUBJECT_ABBREVIATIONS = {
    "Г": "Геометрия", "Р": "Русский язык", "Л": "Литература", "А": "Алгебра",
    "Ф": "Физика", "Х": "Химия", "И": "История",
    "ГЕОМ": "Геометрия", "АЛГ": "Алгебра", "ЛИТ": "Литература", "ИСТ": "История",
    "ИНФ": "Информатика", "КУБ": "Кубановедение", "ФИЗ": "Физкультура",
    "АНГЛ": "Английский язык", "НЕМ": "Немецкий язык", "ОБЖ": "ОБЗР", "ОБЗР": "ОБЗР",
    "М": "Музыка",
    "Cт": "Статистика",
    "CТ": "Статистика",
}

# Листы с тысячами строк (например, «Замена» на 1 048 576 строк) не читаем целиком.
MAX_SHEET_ROWS = 3000


class ScheduleError(Exception):
    """Не удалось разобрать файл расписания."""


def format_teacher_name(name: str) -> str:
    if not name:
        return ""
    surname = name.split()[0]
    return surname.capitalize()


def norm_key(s: str) -> str:
    if not s:
        return ""
    s = s.lower().replace("ё", "е")
    s = re.sub(r"[.,;:]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def find_in_dict(d, key):
    if key in d:
        return d[key]
    for k, v in d.items():
        if key.startswith(k) or k.startswith(key):
            return v
    surname = key.split()[0] if key.split() else key
    for k, v in d.items():
        k_surname = k.split()[0] if k.split() else k
        if surname == k_surname:
            return v
    return None


def subject_for(subjects, teacher: str, day: str = "", occurrence: int = 0) -> str:
    if not teacher or not subjects:
        return ""
    key = norm_key(teacher)
    day_key = norm_key(day) if day else ""
    val = None

    if day_key and day_key in subjects:
        val = find_in_dict(subjects[day_key], key)
    if val is None and "default" in subjects:
        val = find_in_dict(subjects["default"], key)
    if val is None and all(isinstance(v, str) for v in subjects.values()):
        val = find_in_dict(subjects, key)

    if isinstance(val, list):
        if not val:
            return ""
        idx = min(occurrence, len(val) - 1)
        return val[idx]
    if isinstance(val, str):
        return val
    return ""


def precompute_subjects(subjects, day, groups) -> None:
    """Проставляет entries[...]['computed_subject'] для всех уроков."""
    occ_dict = {}
    for g in groups:
        for e in g["entries"]:
            t_key = norm_key(e["teacher"])
            occ = occ_dict.get(t_key, 0)
            e["computed_subject"] = subject_for(subjects, e["teacher"], day, occ)
            occ_dict[t_key] = occ + 1


def parse_extra(extra):
    """Разделяет строку на кабинет (цифры) и приписку (буквы, типа АКР)."""
    cab, note = "", ""
    if extra:
        digits = re.findall(r"\d+", extra)
        letters = re.findall(r"[а-яА-Яa-zA-Z]+", extra)
        if digits:
            cab = " ".join(digits)
        if letters:
            note = " ".join(letters).upper()
            # Одиночная буква «Б» в клетке (например, «8А Б21») не должна
            # подменять предмет на биологию и не должна попадать в текст.
            if note == "Б":
                note = ""
    return cab, note


def format_group(g):
    """Возвращает (учителя, предметы, кабинеты, текст для отправки)."""
    if len(g["entries"]) == 1:
        e = g["entries"][0]
        teacher = format_teacher_name(e["teacher"])
        subject = e.get("computed_subject", "")
        cab, note = parse_extra(e["extra"])

        if note in SUBJECT_ABBREVIATIONS:
            subject = SUBJECT_ABBREVIATIONS[note]
        elif note:
            subject = f"{subject} ({note})" if subject else note

        if subject:
            full_text = f"{subject}   ({teacher})"
        else:
            full_text = f"({teacher})"

        if cab:
            full_text += f" каб. {cab}"

        return teacher, subject, cab, full_text

    teachers, subjects, cabinets, parts_text = [], [], [], []
    for e in g["entries"]:
        teacher = format_teacher_name(e["teacher"])
        subject = e.get("computed_subject", "")
        cab, note = parse_extra(e["extra"])

        if note in SUBJECT_ABBREVIATIONS:
            subject = SUBJECT_ABBREVIATIONS[note]
        elif note:
            subject = f"{subject} ({note})" if subject else note

        teachers.append(teacher)
        subjects.append(subject)
        if cab:
            cabinets.append(cab)

        part = f"{subject} ({teacher})" if subject else f"({teacher})"
        if cab:
            part += f" каб. {cab}"
        parts_text.append(part)

    return ", ".join(teachers), " / ".join(subjects), ", ".join(cabinets), "; ".join(parts_text)


def build_text(groups, class_name: str, day=None, date_str: str = "", include_date: bool = False) -> str:
    header_day = day or "день не указан"
    if include_date and date_str:
        header_day = f"{header_day}, {date_str}"
    lines = [f"Расписание для {class_name} ({header_day})", ""]
    for row_idx, g in enumerate(groups):
        _, _, _, full_text = format_group(g)
        lines.append(f"{row_idx + 1}.   {g['time']}    {full_text}")
    return "\n".join(lines)


def clean_cell(c) -> str:
    if c is None:
        return ""
    s = str(c).strip()
    if hasattr(c, "strftime"):
        s = c.strftime("%H:%M")
    return s


def detect_day(matrix):
    for r in range(min(5, len(matrix))):
        for c in range(len(matrix[r])):
            cell = matrix[r][c]
            if cell:
                d = match_day(cell)
                if d:
                    return d
    return None


def detect_date(matrix, filename: str = "") -> str:
    """Ищет дату вида ДД.ММ в шапке листа, иначе в имени файла."""
    pattern = re.compile(r"(\d{1,2})\.(\d{1,2})(?:\.(\d{2,4}))?")
    for r in range(min(5, len(matrix))):
        for c in range(len(matrix[r])):
            cell = matrix[r][c]
            if not cell:
                continue
            if match_day(cell):
                m = pattern.search(cell)
                if m:
                    day, month, year = m.groups()
                    if year:
                        year = year if len(year) == 4 else "20" + year
                        return f"{int(day):02d}.{int(month):02d}.{year}"
                    return f"{int(day):02d}.{int(month):02d}"
    if filename:
        m = pattern.search(filename)
        if m:
            day, month, year = m.groups()
            if year:
                year = year if len(year) == 4 else "20" + year
                return f"{int(day):02d}.{int(month):02d}.{year}"
            return f"{int(day):02d}.{int(month):02d}"
    return ""


def matrix_from_worksheet(ws, max_rows: int = MAX_SHEET_ROWS):
    matrix = []
    for i, row in enumerate(ws.iter_rows(values_only=True)):
        if i >= max_rows:
            break
        matrix.append([clean_cell(c) for c in row])
    return [r for r in matrix if any(c for c in r)]


def find_schedule_sheet(wb, class_name: str, sheet_name: str | None = None):
    """Возвращает (имя_листа, matrix, day, groups).

    Сначала проверяет активный лист, затем остальные по порядку (пропуская
    огромные листы вроде «Замена»).
    """
    def parse_ws(ws):
        if (ws.max_row or 0) > MAX_SHEET_ROWS * 4:
            return None
        matrix = matrix_from_worksheet(ws)
        if not matrix:
            return None
        day = detect_day(matrix)
        groups = group_entries_by_time(matrix, class_name)
        if not groups:
            return None
        return matrix, day, groups

    if sheet_name:
        if sheet_name not in wb.sheetnames:
            raise ScheduleError(f"В файле нет листа «{sheet_name}»")
        ws = wb[sheet_name]
        parsed = parse_ws(ws)
        if not parsed:
            raise ScheduleError(f"На листе «{sheet_name}» не найдено расписание для класса «{class_name}»")
        matrix, day, groups = parsed
        return sheet_name, matrix, day, groups

    order = []
    try:
        active = wb.active
    except Exception:
        active = None
    if active is not None:
        order.append(active)
    for ws in wb.worksheets:
        if active is None or ws.title != active.title:
            order.append(ws)

    fallback = None
    for ws in order:
        parsed = parse_ws(ws)
        if not parsed:
            continue
        matrix, day, groups = parsed
        if day:
            return ws.title, matrix, day, groups
        if fallback is None:
            fallback = (ws.title, matrix, day, groups)
    if fallback is not None:
        return fallback
    raise ScheduleError(f"Не найден лист с расписанием для класса «{class_name}»")


def analyze_file(path, class_name: str = "8а", subjects=None, sheet_name: str | None = None,
                 include_date: bool = True) -> dict:
    """Полный разбор xlsx: возвращает sheet, day, date, groups, text."""
    try:
        import openpyxl
    except ImportError as e:  # pragma: no cover
        raise ScheduleError("Не установлен openpyxl: pip install openpyxl") from e

    path = Path(path)
    try:
        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    except Exception as e:
        raise ScheduleError(f"Не удалось открыть файл «{path.name}»: {e}") from e
    try:
        name, matrix, day, groups = find_schedule_sheet(wb, class_name, sheet_name)
    finally:
        wb.close()

    date_str = detect_date(matrix, path.name)
    if subjects is not None:
        precompute_subjects(subjects, day, groups)
    text = build_text(groups, class_name, day, date_str, include_date=include_date)
    return {
        "sheet": name,
        "day": day,
        "date": date_str,
        "groups": groups,
        "text": text,
    }


def analyze_matrix(matrix, class_name: str = "8а", subjects=None, day=None,
                   date_str: str = "", include_date: bool = True) -> dict:
    """Разбор уже загруженной матрицы (используется окном)."""
    matrix = [r for r in matrix if any(c for c in r)]
    if day is None:
        day = detect_day(matrix)
    groups = group_entries_by_time(matrix, class_name)
    if subjects is not None:
        precompute_subjects(subjects, day, groups)
    if not date_str:
        date_str = detect_date(matrix)
    text = build_text(groups, class_name, day, date_str, include_date=include_date)
    return {"day": day, "date": date_str, "groups": groups, "text": text}


if __name__ == "__main__":
    import sys

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass

    if len(sys.argv) < 2:
        print("Использование: python schedule_core.py <файл.xlsx> [класс]")
        sys.exit(1)

    import json

    app_dir = Path(__file__).parent
    subjects_path = app_dir / "subjects.json"
    subjects_data = json.loads(subjects_path.read_text(encoding="utf-8-sig")) if subjects_path.exists() else {"default": {}}
    cls = sys.argv[2] if len(sys.argv) > 2 else "8а"
    try:
        result = analyze_file(sys.argv[1], cls, subjects_data, include_date=True)
    except ScheduleError as e:
        print(f"Ошибка: {e}")
        sys.exit(1)
    print(result["text"])
