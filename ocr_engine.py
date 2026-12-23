import re

HEADER_RE = re.compile(r'(школ|смен|время\s*урока)', re.IGNORECASE)
TIME_RE = re.compile(r'\d{1,2}[:.]\d{2}')

EXTRA_MODIFIERS = re.compile(
    r'\b(каб|кабинет|зал|спортзал|мастерск|лаборатор|лекц|актов)\w*\b',
    re.IGNORECASE
)

CLASS_CHAR_VARIANTS = {
    'а': 'аa', 'б': 'б6b', 'в': 'вb8', 'г': 'гrГg', 'д': 'дd', 'е': 'еeё',
    'з': 'з3', 'и': 'иu', 'к': 'кk', 'л': 'лl', 'м': 'мm', 'н': 'нh',
    'о': 'оo0', 'п': 'пn', 'р': 'рp', 'с': 'сc', 'т': 'тt', 'у': 'уy',
    'ф': 'фf', 'х': 'хx', 'ч': 'ч4', 'ш': 'шw',
}

def make_class_pattern(class_name: str):
    parts = []
    for ch in class_name.lower():
        if ch.isdigit():
            parts.append(re.escape(ch))
        else:
            variants = CLASS_CHAR_VARIANTS.get(ch, ch)
            if len(variants) > 1:
                parts.append(r'\s*[' + re.escape(variants) + ']')
            else:
                parts.append(r'\s*' + re.escape(ch))
    body = ''.join(parts)
    
    # Оставляем проверку только на то, что ПЕРЕД цифрой не должно быть букв (чтобы не поймать 18а),
    # но разрешаем буквам идти сразу после (чтобы поймать 8Авсе).
    return re.compile(
        r'(?<![а-яa-z0-9])' + body,
        re.IGNORECASE
    )
def extract_extra(cell_text, class_name):
    pattern = make_class_pattern(class_name)
    t = pattern.sub('', cell_text)
    t = re.sub(r'[,;]+', ' ', t)
    t = re.sub(r'([а-яa-z])(\d)', r'\1 \2', t)
    t = EXTRA_MODIFIERS.sub(' ', t)
    t = re.sub(r'\s+', ' ', t).strip()
    return t.upper()

def find_time_row(matrix):
    best, best_count = None, 0
    for i, row in enumerate(matrix):
        # Приоритет 1: ищем слово "время" в строке
        if any(c and "время" in str(c).lower() for c in row):
            return i, row
            
        # Приоритет 2: ищем строку, где больше всего ячеек со временем
        count = sum(1 for c in row if c and TIME_RE.search(str(c)))
        if count > best_count:
            best_count = count
            best = i
            
    if best_count >= 2:
        return best, matrix[best]
    return None, []

def find_class_entries(matrix, class_name="8а"):
    pattern = make_class_pattern(class_name)
    entries = []
    for i, row in enumerate(matrix):
        if not row: continue
        teacher = (row[0] or "").strip()
        if not teacher or HEADER_RE.search(teacher): continue
        for j in range(1, len(row)):
            cell = row[j] if j < len(row) else ""
            if not cell: continue
            if pattern.search(cell):
                entries.append({
                    'row_idx': i,
                    'col_idx': j,
                    'teacher': teacher,
                    'extra': extract_extra(cell, class_name),
                    'raw': cell,
                })
    return entries

def group_entries_by_time(matrix, class_name="8а"):
    _, times = find_time_row(matrix)
    entries = find_class_entries(matrix, class_name)
    by_col = {}
    for e in entries:
        by_col.setdefault(e['col_idx'], []).append(e)
    result = []
    for col in sorted(by_col.keys()):
        time_str = times[col] if col < len(times) else f"колонка {col}"
        time_str = str(time_str).strip()
        result.append({'time': time_str, 'entries': by_col[col]})
    return result

def _norm_name(s: str) -> str:
    if not s: return ""
    s = s.lower().replace("ё", "е")
    s = re.sub(r'[.,;:]+', ' ', s)
    return re.sub(r'\s+', ' ', s).strip()

DAY_HINTS = {
    "ПОНЕДЕЛЬНИК": ["пон", "пн", "пнд", "понед", "понедельн"],
    "ВТОРНИК":     ["вто", "вт", "втор", "вторн"],
    "СРЕДА":       ["сре", "ср", "срд", "среда"],
    "ЧЕТВЕРГ":     ["чет", "чтв", "четв", "четверг"],
    "ПЯТНИЦА":     ["пят", "пт", "птн", "пятниц"],
    "СУББОТА":     ["суб", "сб", "сбт", "суббот"],
}

def match_day(ocr_text: str, days_list=None):
    if not ocr_text: return None
    key = _norm_name(ocr_text)
    if not key: return None
    key_letters = re.sub(r'\d+', '', key).strip()
    if not key_letters: return None
    candidates = days_list or list(DAY_HINTS.keys())
    for d in candidates:
        if _norm_name(d) == key_letters: return d
    for d in candidates:
        for h in DAY_HINTS.get(d, []):
            if h in key_letters: return d
    return None