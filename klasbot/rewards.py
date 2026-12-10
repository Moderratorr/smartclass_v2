from __future__ import annotations

from pathlib import Path
from typing import Tuple
from datetime import date, datetime


# Налаштування винагороди за оцінки.
# Легко змінити: просто відредагуй цю мапу.
GRADE_REWARD_MAP: dict[int, float] = {
    1: -5,
    2: -4,
    3: -3,
    4: -2,
    5: -1,
    6: 0,
    7: 1.0,
    8: 1.0,
    9: 2.0,
    10: 3.0,
    11: 4.0,
    12: 5.0,
}

# Рівні учня: перехід на наступний рівень через задану кількість очок.
# Зміни POINTS_PER_LEVEL або LEVEL_NAMES за потреби.
LEVEL_NAMES: tuple[str, ...] = (
    "Новачок",
    "Старанний",
    "Відмінник",
    "Легенда",
)
POINTS_PER_LEVEL: float = 100.0


def get_level_from_points(points: float) -> Tuple[str, float | None]:
    """Повертає (назва_рівня, очок_до_наступного_рівня або None якщо вже Легенда)."""
    pts = max(0.0, float(points))
    idx = min(int(pts / POINTS_PER_LEVEL), len(LEVEL_NAMES) - 1)
    level_name = LEVEL_NAMES[idx]
    if idx >= len(LEVEL_NAMES) - 1:
        return level_name, None
    next_threshold = (idx + 1) * POINTS_PER_LEVEL
    return level_name, next_threshold


def get_level_progress_bar(
    points: float,
    width: int = 10,
    filled_char: str = "■",
    empty_char: str = "□",
) -> Tuple[str, float]:
    """Повертає (рядок прогрес-бару, відсоток 0.0–1.0 до наступного рівня)."""
    pts = max(0.0, float(points))
    idx = min(int(pts / POINTS_PER_LEVEL), len(LEVEL_NAMES) - 1)
    if idx >= len(LEVEL_NAMES) - 1:
        return filled_char * width, 1.0
    current_floor = idx * POINTS_PER_LEVEL
    next_floor = (idx + 1) * POINTS_PER_LEVEL
    segment = next_floor - current_floor
    progress = (pts - current_floor) / segment if segment else 0.0
    progress = max(0.0, min(1.0, progress))
    n_filled = int(progress * width + 0.5)
    n_filled = max(0, min(width, n_filled))
    bar = filled_char * n_filled + empty_char * (width - n_filled)
    return bar, progress


def calculate_grade_reward(grade_value: int) -> Tuple[float, float]:
    """Повертає (gold, points) для заданої оцінки.

    За замовчуванням золото та очки однакові.
    Якщо оцінки немає в мапі — винагорода 0.
    """
    reward = GRADE_REWARD_MAP.get(int(grade_value), 0.0)
    return float(reward), float(reward)


# Розклад занять за днями тижня.
# Ключі: 0=Понеділок, 1=Вівторок, 2=Середа, 3=Четвер, 4=Пʼятниця.
# Формат уроку: (початок, кінець, назва_предмету, кабінет_або_місце).
CLASS_SCHEDULE: dict[int, list[tuple[str, str, str, str]]] = {
    0: [  # Понеділок
        ("13:00", "13:45", "Математика", "28"),
        ("13:55", "14:40", "Українська література", "9"),
        ("14:55", "15:40", "Українська мова I / Англійська мова II", "9 / 21"),
        ("15:50", "16:35", "Фізкультура", "спортзал"),
        ("16:40", "17:25", "Пізнаємо природу", "33"),
        ("17:30", "18:15", "Англійська мова I / Українська мова II", "23 / 9"),
    ],
    1: [  # Вівторок
        ("13:00", "13:45", "Українська мова I / Англійська мова II", "9 / 21"),
        ("13:55", "14:40", "Інформатика I / Німецька мова II", "31 / 9"),
        ("14:55", "15:40", "Німецька мова I / Інформатика II", "21 / 30"),
        ("15:50", "16:35", "Математика", "29"),
        ("16:40", "17:25", "Англійська мова I / Українська мова II", "21 / 9"),
        ("17:30", "18:15", "Фізкультура", "спортзал"),
        
    ],
    2: [  # Середа
        ("11:55", "12:40", "Українська мова (разом)", "9"),
        ("13:00", "13:45", "Математика", "9"),
        ("13:55", "14:40", "Українська література", "9"),
        ("14:55", "15:40", "Українська мова I / Англійська мова II", "9 / 23"),
        ("15:50", "16:35", 'ІК "ЗБД"', "40"),
    ],
    3: [  # Четвер
        ("13:00", "13:45", "Математика", "9"),
        ("13:55", "14:40", "Німецька мова (разом)", "20"),
        ("14:55", "15:40", "Пізнаємо природу", "33"),
        ("15:50", "16:35", "Фізкультура", "спортзал"),
        ("16:40", "17:25", "Українська мова II / Українська мова I", "9 / 23"),
        ("17:30", "18:15", "STEM", "22"),
        
    ],
    4: [  # Пʼятниця
        ("13:00", "13:45", 'ІК "Історія і сусп-во"', "37"),
        ("13:55", "14:40", "Математика", "22"),
        ("14:55", "15:40", "STEM", "23"),
        ("15:50", "16:35", "Зарубіжна література", "13"),
        ("16:40", "17:25", "Технології", "38"),
        ("17:30", "18:15", "Музичне мистецтво", "25"),
    ],
}

WEEKDAY_NAMES_UK: tuple[str, ...] = (
    "Понеділок",
    "Вівторок",
    "Середа",
    "Четвер",
    "Пʼятниця",
)

SCHEDULE_IMAGE_DIR = Path(__file__).resolve().parent.parent / "schedule"
SCHEDULE_IMAGE_NAMES_BY_WEEKDAY: dict[int, str] = {
    0: "Monday",
    1: "Tuesday",
    2: "Wednesday",
    3: "Thursday",
    4: "Friday",
}


def _weekday_name_for_date(day: date) -> str:
    return WEEKDAY_NAMES_UK[day.weekday()] if 0 <= day.weekday() < len(WEEKDAY_NAMES_UK) else "Сьогодні"


def get_schedule_image_path_for_date(day: date | datetime | None = None) -> Path | None:
    """Повертає шлях до картинки розкладу для обраної дати, якщо вона є в папці schedule/."""
    current = day or datetime.now()
    if isinstance(current, datetime):
        current = current.date()
    weekday = current.weekday()
    base_name = SCHEDULE_IMAGE_NAMES_BY_WEEKDAY.get(weekday, "Monday")
    for ext in (".png", ".jpg", ".jpeg", ".webp"):
        candidate = SCHEDULE_IMAGE_DIR / f"{base_name}{ext}"
        if candidate.exists():
            return candidate
    return None


def get_schedule_text_for_date(day: date | datetime | None = None) -> str:
    """Повертає текст розкладу для заданої дати."""
    current = day or datetime.now()
    if isinstance(current, datetime):
        current = current.date()
    weekday = current.weekday()
    lessons = CLASS_SCHEDULE.get(weekday)
    if not lessons:
        return (
            f"📌 Розклад на {_weekday_name_for_date(current)}\n\n"
            "Сьогодні немає уроків. Можна відпочити 🙂"
        )

    lines: list[str] = [
        f"📌 Розклад на {_weekday_name_for_date(current)}",
        "",
    ]

    for idx, (start, end, subject, room) in enumerate(lessons, start=1):
        room_part = f" ({room})" if room else ""
        lines.append(f"{idx}) {start}–{end} — {subject}{room_part}")

    return "\n".join(lines)


def get_today_schedule_text(now: datetime | None = None) -> str:
    """Повертає готовий текст розкладу на сьогодні.

    Якщо сьогодні вихідний або розклад не заданий — повертає дружнє повідомлення.
    """
    return get_schedule_text_for_date(now or datetime.now())

