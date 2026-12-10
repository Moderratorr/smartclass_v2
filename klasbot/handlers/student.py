import logging
from datetime import datetime, timedelta

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    Message,
)
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_config
from ..database.crud import (
    add_transaction,
    get_active_ban_for_user,
    get_all_subjects,
    get_item_reserved_count,
    get_or_create_class_fund,
    get_ratings_monthly,
    get_ratings_semester,
    get_user_by_telegram_id,
    get_user_transactions,
    get_active_promo,
)
from ..database.models import ClassFund, Complaint, Grade, Purchase, ShopItem, Subject, User
from ..keyboards.buttons import (
    class_fund_confirm_keyboard,
    class_fund_keyboard,
    grade_approve_keyboard,
    main_menu_keyboard,
    purchase_approve_keyboard,
    shop_buy_keyboard,
    shop_items_keyboard,
    subjects_keyboard,
)
from ..middlewares.auth import Role
from ..rewards import (
    WEEKDAY_NAMES_UK,
    get_level_from_points,
    get_level_progress_bar,
    get_schedule_image_path_for_date,
)


router = Router(name="student")


def build_feedback_action_markup(user_id: int, complaint_id: int | None = None) -> InlineKeyboardMarkup:
    """Кнопки для фідбеку: відповідь + відхилення конкретного повідомлення."""
    callback_reply = f"reply_to_user:{user_id}" if complaint_id is None else f"reply_to_user:{user_id}:{complaint_id}"
    inline_keyboard = [[
        InlineKeyboardButton(text="💬 Відповісти", callback_data=callback_reply),
    ]]
    if complaint_id is not None:
        inline_keyboard.append([
            InlineKeyboardButton(text="❌ Відхилити", callback_data=f"reject_feedback:{user_id}:{complaint_id}"),
        ])
    return InlineKeyboardMarkup(inline_keyboard=inline_keyboard)


def build_schedule_day_selector() -> InlineKeyboardMarkup:
    """Inline-кнопки для вибору дня розкладу: зараз / завтра / потрібний день."""
    keyboard = [
        [
            InlineKeyboardButton(text="📅 Сьогодні", callback_data="schedule_day:today"),
            InlineKeyboardButton(text="➡️ Завтра", callback_data="schedule_day:tomorrow"),
        ],
        [
            InlineKeyboardButton(text="Пн", callback_data="schedule_day:0"),
            InlineKeyboardButton(text="Вт", callback_data="schedule_day:1"),
            InlineKeyboardButton(text="Ср", callback_data="schedule_day:2"),
        ],
        [
            InlineKeyboardButton(text="Чт", callback_data="schedule_day:3"),
            InlineKeyboardButton(text="Пт", callback_data="schedule_day:4"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=keyboard)


class GradeStates(StatesGroup):
    waiting_subject = State()
    waiting_grade = State()


class ClassFundStates(StatesGroup):
    waiting_amount = State()
    waiting_confirm = State()


class ComplaintStates(StatesGroup):
    waiting_kind = State()
    waiting_anonymous_choice = State()
    waiting_text = State()


def _normalize_text(value: str | None) -> str:
    if value is None:
        return ""
    return value.replace("\u200b", "").strip()


def _format_amount(value: float) -> str:
    if value is None:
        return "0"
    if float(value).is_integer():
        return f"{int(value):+d}"
    return f"{value:+.2f}"


def _get_schedule_day_label(day_obj: datetime) -> str:
    return WEEKDAY_NAMES_UK[day_obj.weekday()] if 0 <= day_obj.weekday() < len(WEEKDAY_NAMES_UK) else "Сьогодні"


async def _get_active_user(
    session: AsyncSession,
    telegram_id: int,
) -> User | None:
    user = await get_user_by_telegram_id(session, telegram_id)
    if not user or user.status != "active":
        return None

    # Якщо є активний тимчасовий бан, вважаємо користувача неактивним
    ban = await get_active_ban_for_user(session, user)
    if ban is not None:
        return None
    return user


@router.message(F.text == "⚜️ Мої транзакції")
async def my_transactions(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    await state.clear()

    user = await _get_active_user(session, message.from_user.id)
    if not user:
        await message.answer(
            "Ти ще не активований у системі.\n"
            "Спочатку пройди реєстрацію через /start.",
            reply_markup=main_menu_keyboard(is_admin=(role == Role.ADMIN)),
        )
        return

    transactions = await get_user_transactions(session, user, limit=20)

    if not transactions:
        await message.answer(
            "У тебе ще немає транзакцій.",
            reply_markup=main_menu_keyboard(is_admin=(role == Role.ADMIN)),
        )
        return

    lines = ["👤 <b>Останні транзакції</b>:"]
    for tx in transactions:
        gold_str = _format_amount(tx.gold_change)
        points_str = _format_amount(tx.points_change)

        positive = (tx.gold_change or 0) > 0 or (tx.points_change or 0) > 0
        negative = (tx.gold_change or 0) < 0 or (tx.points_change or 0) < 0
        if positive:
            mark = "✅"
        elif negative:
            mark = "❌"
        else:
            mark = "➖"

        desc = tx.description or "Без опису"
        lines.append(
            f"{mark} {gold_str} 👤 {points_str} ⭐ — {desc}"
        )

    await message.answer(
        "\n".join(lines),
        reply_markup=main_menu_keyboard(is_admin=(role == Role.ADMIN)),
    )


@router.message(F.text == "👤 Особистий кабінет")
async def personal_cabinet(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    """Показати коротку картку учня: ПІБ, баланс, рівень з прогресом, серія, місця в рейтингах."""
    await state.clear()

    user = await _get_active_user(session, message.from_user.id)
    if not user:
        await message.answer(
            "Ти ще не активований у системі.\n"
            "Спочатку пройди реєстрацію через /start.",
            reply_markup=main_menu_keyboard(is_admin=(role == Role.ADMIN)),
        )
        return

    now = datetime.utcnow()
    month_label = now.strftime("%Y-%m")
    semester = "S1" if now.month <= 6 else "S2"
    semester_label = f"{now.year}-{semester}"

    monthly_rows = list(await get_ratings_monthly(session, month_label))
    semester_rows = list(await get_ratings_semester(session, semester_label))

    # Пошук місця та очок у місячному рейтингу
    monthly_place = "поки немає даних"
    monthly_points = None
    for idx, (u, points) in enumerate(monthly_rows, start=1):
        if u.id == user.id:
            monthly_place = f"{idx}-є"
            monthly_points = float(points or 0.0)
            break

    # Пошук місця та очок у семестровому рейтингу
    sem_place = "поки немає даних"
    sem_points = None
    for idx, (u, points) in enumerate(semester_rows, start=1):
        if u.id == user.id:
            sem_place = f"{idx}-є"
            sem_points = float(points or 0.0)
            break

    points_val = float(user.points or 0.0)
    level_name, next_level_at = get_level_from_points(points_val)
    level_bar, level_pct = get_level_progress_bar(points_val)
    streak = user.current_streak or 0

    text_lines = [
        f"👤 <b>{user.last_name} {user.first_name}</b>",
        f"🏆 <b>Рівень</b>: {level_name}",
        f"   {level_bar} ({int(level_pct * 100)}%)",
    ]
    
    if streak > 0:
        text_lines.append(f"🔥 <b>Серія</b>: {streak} навчальних днів підряд з оцінками")
    text_lines.extend([
        "",
        f"💰 Золото: <b>{(user.gold or 0.0):.1f}</b>",
        f"⭐ Очки: <b>{points_val:.1f}</b>",
        "",
        "📅 <b>Місце цього місяця</b>: "
        + (f"{monthly_place} ({monthly_points:.1f} очок)" if monthly_points is not None else monthly_place),
        "📘 <b>Місце за семестр</b>: "
        + (f"{sem_place} ({sem_points:.1f} очок)" if sem_points is not None else sem_place),
    ])

    await message.answer(
        "\n".join(text_lines),
        reply_markup=main_menu_keyboard(is_admin=(role == Role.ADMIN)),
    )


async def _render_schedule_in_message(message: Message, target_day: datetime | None = None, reply_markup=None) -> None:
    """Показати розклад у вигляді фото: оновлюємо картинку для нового дня без текстового запасного варіанту."""
    day_obj = target_day or datetime.now()
    schedule_image = get_schedule_image_path_for_date(day_obj)
    day_label = _get_schedule_day_label(day_obj)
    marker = reply_markup or build_schedule_day_selector()

    if schedule_image is None:
        fallback_text = "📌 Для цього дня розклад ще не завантажений. Обери інший день або попроси вчителя додати картинку."
        try:
            await message.edit_text(fallback_text, reply_markup=marker)
        except Exception:
            await message.answer(fallback_text, reply_markup=marker)
        return

    try:
        await message.edit_media(
            media=InputMediaPhoto(
                media=FSInputFile(str(schedule_image)),
                caption=f"📌 Розклад на {day_label}",
            ),
            reply_markup=marker,
        )
        return
    except Exception:
        try:
            await message.delete()
        except Exception:
            pass
        await message.answer_photo(
            photo=FSInputFile(str(schedule_image)),
            caption=f"📌 Розклад на {day_label}",
            reply_markup=marker,
        )


async def _send_schedule_for_day(message: Message, target_day: datetime | None = None, reply_markup=None) -> None:
    """Відправити розклад для конкретного дня тільки у вигляді картинки."""
    day_obj = target_day or datetime.now()
    schedule_image = get_schedule_image_path_for_date(day_obj)
    day_label = _get_schedule_day_label(day_obj)
    marker = reply_markup or build_schedule_day_selector()

    if schedule_image is None:
        await message.answer(
            "📌 Для цього дня розклад ще не завантажений. Обери інший день або попроси вчителя додати картинку.",
            reply_markup=marker,
        )
        return

    await message.answer_photo(
        photo=FSInputFile(str(schedule_image)),
        caption=f"📌 Розклад на {day_label}",
        reply_markup=marker,
    )


@router.message(F.text == "📌 Розклад")
async def today_schedule(
    message: Message,
    state: FSMContext,
    role: str,
) -> None:
    """Показати розклад уроків на сьогодні з можливістю вибрати інший день."""
    await state.clear()
    await _send_schedule_for_day(
        message,
        target_day=datetime.now(),
        reply_markup=build_schedule_day_selector(),
    )


@router.callback_query(F.data.startswith("schedule_day:"))
async def schedule_day_callback(
    callback: CallbackQuery,
    role: str,
) -> None:
    if not callback.message:
        await callback.answer("Розклад недоступний.", show_alert=True)
        return

    payload = callback.data.split(":", 1)[1]
    today_dt = datetime.now()
    today_date = today_dt.date()

    if payload == "today":
        target_dt = today_dt
    elif payload == "tomorrow":
        target_date = today_date + timedelta(days=1)
        target_dt = datetime.combine(target_date, datetime.min.time())
    else:
        try:
            weekday = int(payload)
        except ValueError:
            await callback.answer("Некоректний день.", show_alert=True)
            return

        delta_days = (weekday - today_date.weekday())
        if delta_days < 0:
            delta_days += 7
        target_date = today_date + timedelta(days=delta_days)
        if target_date.weekday() != weekday:
            target_date += timedelta(days=7)
        target_dt = datetime.combine(target_date, datetime.min.time())

    await _render_schedule_in_message(
        callback.message,
        target_day=target_dt,
        reply_markup=build_schedule_day_selector(),
    )
    await callback.answer(f"Показую розклад на {_get_schedule_day_label(target_dt)}")


@router.message(F.text == "📚 Подати оцінку")
async def start_grade_submission(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    await state.clear()

    user = await _get_active_user(session, message.from_user.id)
    if not user or user.role != "student":
        await message.answer(
            "Подавати оцінки можуть лише активні учні.\n"
            "Переконайся, що ти зареєстрований як учень.",
            reply_markup=main_menu_keyboard(is_admin=(role == Role.ADMIN)),
        )
        return

    subjects = await get_all_subjects(session)
    subject_items = [(s.id, s.name) for s in subjects]
    if not subject_items:
        await message.answer(
            "Поки що немає жодного предмету.\n"
            "Попроси вчителя додати предмети в адмін-панелі."
        )
        return

    await state.set_state(GradeStates.waiting_subject)
    await message.answer(
        "Обери предмет, з якого хочеш подати оцінку:",
        reply_markup=subjects_keyboard(subject_items),
    )


@router.callback_query(GradeStates.waiting_subject, F.data.startswith("subject:"))
async def select_subject(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
) -> None:
    _, subject_id_str = callback.data.split(":", 1)
    try:
        subject_id = int(subject_id_str)
    except ValueError:
        await callback.answer("Некоректні дані.", show_alert=True)
        return

    subject = await session.get(Subject, subject_id)
    if not subject or not subject.is_active:
        await callback.answer("Предмет не знайдено.", show_alert=True)
        return

    subject_name = subject.name
    await state.update_data(subject=subject_name)
    await state.set_state(GradeStates.waiting_grade)

    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.message.answer(
            f"Введи, будь ласка, свою оцінку з предмету <b>{subject_name}</b> "
            "(тільки число, наприклад 12)."
        )

    await callback.answer()


@router.message(GradeStates.waiting_grade)
async def enter_grade(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    bot: Bot,
    role: str,
) -> None:
    data = await state.get_data()
    subject = data.get("subject")
    if not subject:
        await message.answer(
            "Сталася помилка зі станом. Спробуй ще раз натиснути «👤 Подати оцінку»."
        )
        await state.clear()
        return

    text = (message.text or "").strip()
    try:
        grade_value = int(text)
    except ValueError:
        await message.answer("Оцінка має бути цілим числом (наприклад, 12).")
        return

    if grade_value < 1 or grade_value > 12:
        await message.answer("Оцінка має бути в діапазоні від 1 до 12.")
        return

    user = await _get_active_user(session, message.from_user.id)
    if not user or user.role != "student":
        await message.answer(
            "Подавати оцінки можуть лише активні учні.\n"
            "Переконайся, що ти зареєстрований як учень.",
            reply_markup=main_menu_keyboard(is_admin=(role == Role.ADMIN)),
        )
        await state.clear()
        return

    grade = Grade(
        user_id=user.id,
        subject=subject,
        grade=grade_value,
        gold_earned=0.0,
        points_earned=0.0,
        status="pending",
    )
    session.add(grade)
    await session.commit()
    await session.refresh(grade)

    cfg = get_config()
    username_part = (
        f"@{message.from_user.username}" if message.from_user.username else "немає"
    )

    log_text = (
        "📝 <b>Новий запит на зарахування оцінки</b>\n"
        f"Учень: <b>{user.last_name} {user.first_name}</b>\n"
        f"Telegram: {username_part} (id: <code>{message.from_user.id}</code>)\n"
        f"Предмет: <b>{subject}</b>\n"
        f"Оцінка: <b>{grade_value}</b>\n"
        f"Grade ID: <code>{grade.id}</code>"
    )

    await bot.send_message(
        chat_id=cfg.log_chat_id,
        text=log_text,
        reply_markup=grade_approve_keyboard(grade.id),
    )

    await state.clear()
    await message.answer(
        "Твій запит на зарахування оцінки надіслано вчителю.\n"
        "Очікуй підтвердження.",
        reply_markup=main_menu_keyboard(is_admin=(role == Role.ADMIN)),
    )


@router.message(F.text == "📊 Рейтинг")
async def show_rating(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    await state.clear()

    user = await _get_active_user(session, message.from_user.id)
    if not user:
        await message.answer(
            "Ти ще не активований у системі.\n"
            "Спочатку пройди реєстрацію через /start.",
            reply_markup=main_menu_keyboard(is_admin=(role == Role.ADMIN)),
        )
        return

    now = datetime.utcnow()
    month_label = now.strftime("%Y-%m")
    semester = "S1" if now.month <= 6 else "S2"
    semester_label = f"{now.year}-{semester}"

    monthly_rows = list(await get_ratings_monthly(session, month_label))
    semester_rows = list(await get_ratings_semester(session, semester_label))

    lines: list[str] = []
    top_n = 5

    lines.append(f"📅 <b>Рейтинг за місяць {month_label}</b>:")
    if monthly_rows:
        my_index: int | None = None
        my_points: float | None = None
        for idx, (u, points) in enumerate(monthly_rows, start=1):
            marker = " ← ти тут" if u.id == user.id else ""
            if idx <= top_n:
                lines.append(
                    f"{idx}. {u.last_name} {u.first_name}{marker}"
                )
            if u.id == user.id:
                my_index = idx
                my_points = float(points or 0.0)
        if my_index is not None and my_points is not None:
            lines.append("")
            lines.append(
                f"Зараз ти на <b>{my_index}</b>-му місці."
            )
            
            if my_index > 1 and my_index - 2 < len(monthly_rows):
                prev_points = float(monthly_rows[my_index - 2][1] or 0.0)
                diff_up = prev_points - my_points
                if diff_up > 0:
                    lines.append(
                        f"До наступного місця не вистачає <b>{diff_up:.1f}</b> очок."
                    )
            next_idx = my_index  # наступний за нами (0-based)
            if 0 <= next_idx < len(monthly_rows):
                next_points = float(monthly_rows[next_idx][1] or 0.0)
                diff_down = my_points - next_points
                if diff_down > 0:
                    lines.append(
                        f"Тебе наздоганяють: різниця з наступним місцем <b>{diff_down:.1f}</b> очок."
                    )
        else:
            lines.append(
                "Тебе ще немає в місячному рейтингу — набирай очки, щоб потрапити в топ!"
            )
    else:
        lines.append("Ще немає даних за цей місяць.")

    lines.append("")
    lines.append(f"📘 <b>Рейтинг за семестр {semester_label}</b>:")
    if semester_rows:
        my_index_s: int | None = None
        my_points_s: float | None = None
        for idx, (u, points) in enumerate(semester_rows, start=1):
            marker = " ← ти тут" if u.id == user.id else ""
            if idx <= top_n:
                lines.append(
                    f"{idx}. {u.last_name} {u.first_name}{marker}"
                )
            if u.id == user.id:
                my_index_s = idx
                my_points_s = float(points or 0.0)
        if my_index_s is not None and my_points_s is not None:
            lines.append("")
            lines.append(
                f"Зараз ти на <b>{my_index_s}</b>-му місці."
            )
            if my_index_s > 1 and my_index_s - 2 < len(semester_rows):
                prev_points = float(semester_rows[my_index_s - 2][1] or 0.0)
                diff_up = prev_points - my_points_s
                if diff_up > 0:
                    lines.append(
                        f"До наступного місця в семестровому рейтингу не вистачає <b>{diff_up:.1f}</b> очок."
                    )
            next_idx_s = my_index_s
            if 0 <= next_idx_s < len(semester_rows):
                next_points = float(semester_rows[next_idx_s][1] or 0.0)
                diff_down = my_points_s - next_points
                if diff_down > 0:
                    lines.append(
                        f"Тебе наздоганяють у семестровому рейтингу: різниця з наступним місцем <b>{diff_down:.1f}</b> очок."
                    )
        else:
            lines.append(
                "Тебе ще немає в семестровому рейтингу — все попереду!"
            )
    else:
        lines.append("Ще немає даних за цей семестр.")

    await message.answer(
        "\n".join(lines),
        reply_markup=main_menu_keyboard(is_admin=(role == Role.ADMIN)),
    )


@router.message(F.text == "💰 Копілка класу")
async def class_fund_view(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    await state.clear()

    user = await _get_active_user(session, message.from_user.id)
    if not user:
        await message.answer(
            "Ти ще не активований у системі.\n"
            "Спочатку пройди реєстрацію через /start.",
            reply_markup=main_menu_keyboard(is_admin=(role == Role.ADMIN)),
        )
        return

    fund = await get_or_create_class_fund(session)

    balance = fund.balance or 0.0
    text_lines = [
        "🏦 <b>Копілка класу</b>",
        f"Поточний баланс: <b>{balance:.2f}</b> золота.",
    ]

    if fund.goal_amount and fund.goal_description:
        text_lines.append(
            f"Мета: зібрати <b>{fund.goal_amount:.2f}</b> на {fund.goal_description}."
        )

    text_lines.append("\nЩоб зробити внесок, натисни кнопку нижче.")

    await message.answer(
        "\n".join(text_lines),
        reply_markup=class_fund_keyboard(vote_options=None),
    )


@router.callback_query(F.data == "fund_transfer:start")
async def class_fund_start(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
) -> None:
    user = await _get_active_user(session, callback.from_user.id)
    if not user:
        await callback.answer("Спочатку пройди реєстрацію та активацію.", show_alert=True)
        return

    await state.set_state(ClassFundStates.waiting_amount)

    if callback.message:
        await callback.message.answer(
            "Введи суму золота, яку хочеш переказати до копілки класу "
            "(тільки число, наприклад 5 або 2.5)."
        )

    await callback.answer()


@router.message(ClassFundStates.waiting_amount)
async def class_fund_enter_amount(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
) -> None:
    user = await _get_active_user(session, message.from_user.id)
    if not user:
        await message.answer(
            "Ти ще не активований у системі.\n"
            "Спочатку пройди реєстрацію через /start.",
        )
        await state.clear()
        return

    text = (message.text or "").replace(",", ".").strip()
    try:
        amount = float(text)
    except ValueError:
        await message.answer("Сума має бути числом. Спробуй ще раз.")
        return

    if amount <= 0:
        await message.answer("Сума має бути більшою за нуль.")
        return

    if (user.gold or 0.0) < amount:
        await message.answer(
            "Недостатньо золота для такого переказу. Обери меншу суму."
        )
        await state.clear()
        return

    await state.update_data(fund_amount=amount)
    await state.set_state(ClassFundStates.waiting_confirm)

    await message.answer(
        f"Ти хочеш переказати <b>{amount:.2f}</b> золота до копілки класу.\n"
        "Підтверджуєш?",
        reply_markup=class_fund_confirm_keyboard(amount),
    )


@router.callback_query(ClassFundStates.waiting_confirm, F.data == "fund_cancel")
async def class_fund_cancel(
    callback: CallbackQuery,
    state: FSMContext,
) -> None:
    await state.clear()
    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.message.answer("Переказ до копілки скасовано.")
    await callback.answer("Скасовано.")


@router.callback_query(ClassFundStates.waiting_confirm, F.data.startswith("fund_confirm:"))
async def class_fund_confirm(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    bot: Bot,
) -> None:
    user = await _get_active_user(session, callback.from_user.id)
    if not user:
        await callback.answer("Твій акаунт більше не активний.", show_alert=True)
        await state.clear()
        return

    data = await state.get_data()
    amount_state = data.get("fund_amount")

    try:
        # Беремо суму зі стану, а не з callback_data, щоб уникнути підтасувань
        amount = float(amount_state)
    except (TypeError, ValueError):
        await callback.answer("Дані переказу втрачено. Спробуй ще раз.", show_alert=True)
        await state.clear()
        return

    if amount <= 0:
        await callback.answer("Некоректна сума.", show_alert=True)
        await state.clear()
        return

    # Повторно перевіряємо баланс
    if (user.gold or 0.0) < amount:
        await callback.answer(
            "Недостатньо золота для такого переказу.", show_alert=True
        )
        await state.clear()
        return

    fund = await get_or_create_class_fund(session)

    # Списуємо золото в учня та додаємо до фонду (points не змінюємо)
    await add_transaction(
        session=session,
        user=user,
        gold_change=-amount,
        points_change=0.0,
        type="fund",
        description="Переказ до копілки класу",
        confirmed_by=None,
        update_balance=True,
    )

    fund.balance = (fund.balance or 0.0) + amount
    await session.commit()

    await state.clear()

    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.message.answer(
            f"Дякуємо! Ти переказав(ла) <b>{amount:.2f}</b> золота до копілки класу."
        )

    # Лог у службовий чат
    cfg = get_config()
    log_text = (
        "🏦 <b>Переказ до копілки класу</b>\n"
        f"Учень: <b>{user.last_name} {user.first_name}</b> "
        f"(tg id: <code>{callback.from_user.id}</code>)\n"
        f"Сума: <b>{amount:.2f}</b> золота.\n"
        f"Новий баланс копілки: <b>{fund.balance:.2f}</b>."
    )
    await bot.send_message(chat_id=cfg.log_chat_id, text=log_text)

    await callback.answer("Переказ виконано.")


@router.message(F.text == "🏪 Крамничка")
async def shop_view(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    await state.clear()

    user = await _get_active_user(session, message.from_user.id)
    if not user:
        await message.answer(
            "Ти ще не активований у системі.\n"
            "Спочатку пройди реєстрацію через /start.",
            reply_markup=main_menu_keyboard(is_admin=(role == Role.ADMIN)),
        )
        return

    stmt = select(ShopItem).where(ShopItem.is_active.is_(True)).order_by(
        ShopItem.item_type, ShopItem.price
    )
    result = await session.execute(stmt)
    items = list(result.scalars().all())

    if not items:
        await message.answer(
            "Крамничка порожня. Попроси вчителя додати товари 🙂",
            reply_markup=main_menu_keyboard(is_admin=(role == Role.ADMIN)),
        )
        return

    personal_items = [i for i in items if i.item_type == "personal"]
    class_items = [i for i in items if i.item_type == "class"]

    personal_buttons: list[tuple[int, str]] = []
    for item in personal_items:
        if item.quantity is not None:
            reserved = await get_item_reserved_count(session, item.id)
            remaining = item.quantity - reserved
            if remaining <= 0:
                continue
        personal_buttons.append((item.id, item.name))

    class_buttons: list[tuple[int, str]] = []
    for item in class_items:
        if item.quantity is not None:
            reserved = await get_item_reserved_count(session, item.id)
            remaining = item.quantity - reserved
            if remaining <= 0:
                continue
        class_buttons.append((item.id, item.name))

    if personal_buttons:
        await message.answer(
            "🛍 <b>Особисті товари</b>.\nОбери товар, щоб побачити деталі:",
            reply_markup=shop_items_keyboard(personal_buttons),
        )

    if class_buttons:
        await message.answer(
            "🏫 <b>Товари для класу</b>.\nОбери товар, щоб побачити деталі:",
            reply_markup=shop_items_keyboard(class_buttons),
        )

    if not personal_buttons and not class_buttons:
        await message.answer(
            "Зараз у магазині немає доступних товарів. Попроси вчителя додати нові 🙂",
            reply_markup=main_menu_keyboard(is_admin=(role == Role.ADMIN)),
        )
        return

    await message.answer(
        "Щоб повернутись до головного меню, скористайся кнопками нижче.",
        reply_markup=main_menu_keyboard(is_admin=(role == Role.ADMIN)),
    )


@router.callback_query(F.data.startswith("shop_item:"))
async def shop_item_details(
    callback: CallbackQuery,
    session: AsyncSession,
    role: str,
) -> None:
    user = await _get_active_user(session, callback.from_user.id)
    if not user:
        await callback.answer(
            "Спочатку пройди реєстрацію та активацію.", show_alert=True
        )
        return

    try:
        _, item_id_str = callback.data.split(":", 1)
        item_id = int(item_id_str)
    except (ValueError, AttributeError):
        await callback.answer("Некоректні дані товару.", show_alert=True)
        return

    item = await session.get(ShopItem, item_id)
    if not item or not item.is_active:
        await callback.answer("Цей товар більше недоступний.", show_alert=True)
        return

    remaining_text = "безліміт"
    if item.quantity is not None:
        reserved = await get_item_reserved_count(session, item.id)
        remaining = item.quantity - reserved
        if remaining <= 0:
            item.is_active = False
            await session.commit()
            await callback.answer("Цей товар вже закінчився.", show_alert=True)
            return
        remaining_text = str(remaining)

    promo = await get_active_promo(session)
    discount = (promo.discount_percent or 0) if promo else 0
    effective_price = item.price * (1 - discount / 100.0) if discount else item.price

    prefix = "🛒" if item.item_type == "personal" else "🎁"
    price_line = f"Ціна: <b>{effective_price:.2f}</b> золота"
    if discount:
        price_line += f" (знижка {discount:.0f}%: було {item.price:.2f})"
    price_line += "\n"
    text = (
        f"{prefix} <b>{item.name}</b>\n"
        f"{item.description}\n"
        f"{price_line}"
        f"Залишилось: <b>{remaining_text}</b>"
    )

    if callback.message:
        await callback.message.answer(text, reply_markup=shop_buy_keyboard(item.id))

    await callback.answer()


@router.callback_query(F.data.startswith("shop_buy:"))
async def shop_buy_callback(
    callback: CallbackQuery,
    session: AsyncSession,
    bot: Bot,
) -> None:
    user = await _get_active_user(session, callback.from_user.id)
    if not user:
        await callback.answer(
            "Спочатку пройди реєстрацію та активацію.", show_alert=True
        )
        return

    try:
        _, item_id_str = callback.data.split(":", 1)
        item_id = int(item_id_str)
    except (ValueError, AttributeError):
        await callback.answer("Некоректні дані товару.", show_alert=True)
        return

    item = await session.get(ShopItem, item_id)
    if not item or not item.is_active:
        await callback.answer("Цей товар більше недоступний.", show_alert=True)
        return

    # Перевіряємо залишок
    if item.quantity is not None:
        reserved = await get_item_reserved_count(session, item.id)
        remaining = item.quantity - reserved
        if remaining <= 0:
            # Якщо товар закінчився, приховуємо його з магазину
            item.is_active = False
            await session.commit()
            await callback.answer("Цей товар вже закінчився.", show_alert=True)
            return

    # Визначаємо, з якого балансу оплачується
    payer = "user" if item.item_type == "personal" else "class_fund"
    fund: ClassFund | None = None

    promo = await get_active_promo(session)
    discount = (promo.discount_percent or 0) if promo else 0
    effective_price = item.price * (1 - discount / 100.0) if discount else item.price

    if payer == "user":
        # Перевіряємо баланс учня (тільки gold)
        if (user.gold or 0.0) < effective_price:
            await callback.answer(
                "Недостатньо золота для покупки цього товару.", show_alert=True
            )
            return
    else:
        fund = await get_or_create_class_fund(session)
        if (fund.balance or 0.0) < effective_price:
            await callback.answer(
                "У копілці класу недостатньо золота для цього товару.",
                show_alert=True,
            )
            return

    cfg = get_config()

    # Створюємо покупку
    from ..database.models import Purchase  # local import to avoid circular

    purchase = Purchase(
        user_id=user.id,
        item_id=item.id,
        status="approved" if item.auto_confirm else "pending",
    )
    session.add(purchase)
    await session.commit()
    await session.refresh(purchase)

    username_part = (
        f"@{callback.from_user.username}" if callback.from_user.username else "немає"
    )

    if item.auto_confirm:
        # Автоматичне підтвердження: списуємо золото або з учня, або з копілки класу
        if payer == "user":
            await add_transaction(
                session=session,
                user=user,
                gold_change=-effective_price,
                points_change=0.0,
                type="purchase",
                description=f"Покупка: {item.name}",
                confirmed_by=None,
                update_balance=True,
            )
            await session.commit()
        else:
            assert fund is not None
            fund.balance = (fund.balance or 0.0) - effective_price
            fund.updated_at = datetime.utcnow()
            await session.commit()

        # Лог у службовий чат
        payer_text = "особистий баланс" if payer == "user" else "копілка класу"
        log_text = (
            "🛒 <b>Автопокупка товару</b>\n"
            f"Учень: <b>{user.last_name} {user.first_name}</b>\n"
            f"Telegram: {username_part} (id: <code>{callback.from_user.id}</code>)\n"
            f"Товар: <b>{item.name}</b> (тип: {item.item_type})\n"
            f"Оплата: <b>{payer_text}</b>\n"
            f"Сума: <b>{effective_price:.2f}</b> золота.\n"
            f"Purchase ID: <code>{purchase.id}</code>"
        )
        await bot.send_message(chat_id=cfg.log_chat_id, text=log_text)

        # Повідомляємо учня
        try:
            if payer == "user":
                msg = (
                    f"✅ Покупку товару <b>{item.name}</b> підтверджено.\n"
                    f"З твого балансу списано <b>{effective_price:.2f}</b> золота."
                )
            else:
                msg = (
                    f"✅ Покупку товару <b>{item.name}</b> підтверджено.\n"
                    f"З копілки класу списано <b>{effective_price:.2f}</b> золота."
                )
            await callback.message.answer(msg)
        except Exception:
            pass

        await callback.answer("Покупку підтверджено.")
    else:
        # Запит на підтвердження адміном
        payer_text = "особистий баланс" if payer == "user" else "копілка класу"
        log_text = (
            "🛒 <b>Новий запит на покупку</b>\n"
            f"Учень: <b>{user.last_name} {user.first_name}</b>\n"
            f"Telegram: {username_part} (id: <code>{callback.from_user.id}</code>)\n"
            f"Товар: <b>{item.name}</b> (тип: {item.item_type})\n"
            f"Оплата: <b>{payer_text}</b>\n"
            f"Сума: <b>{effective_price:.2f}</b> золота.\n"
            f"Purchase ID: <code>{purchase.id}</code>"
        )
        await bot.send_message(
            chat_id=cfg.log_chat_id,
            text=log_text,
            reply_markup=purchase_approve_keyboard(purchase.id),
        )

        try:
            await callback.message.answer(
                "Твій запит на покупку надіслано вчителю.\n"
                "Очікуй підтвердження."
            )
        except Exception:
            pass

        await callback.answer("Запит на покупку відправлено.")


@router.message(F.text == "📩 Повідомлення вчителю")
async def teacher_menu(
    message: Message,
    state: FSMContext,
    role: str,
) -> None:
    await state.clear()

    from aiogram.types import ReplyKeyboardMarkup, KeyboardButton

    keyboard = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="👤 Скарга"), KeyboardButton(text="👤 Пропозиція")],
            [KeyboardButton(text="❌ Скасувати")],
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )

    await state.set_state(ComplaintStates.waiting_kind)
    await message.answer(
        "Що саме ти хочеш надіслати вчителю?",
        reply_markup=keyboard,
    )


@router.message(ComplaintStates.waiting_kind)
async def complaint_choose_kind(
    message: Message,
    state: FSMContext,
    role: str,
) -> None:
    text = _normalize_text(message.text)
    if text in {"❌ Скасувати", "/cancel"}:
        await state.clear()
        await message.answer(
            "Дію скасовано.",
            reply_markup=main_menu_keyboard(is_admin=(role == Role.ADMIN)),
        )
        return

    choice = text.replace("👤", "").strip().lower()
    if choice in {"скарга", "complaint"}:
        await state.update_data(kind="complaint")

        from aiogram.types import ReplyKeyboardMarkup, KeyboardButton

        keyboard = ReplyKeyboardMarkup(
            keyboard=[
                [KeyboardButton(text="Анонімно"), KeyboardButton(text="З іменем")],
                [KeyboardButton(text="❌ Скасувати")],
            ],
            resize_keyboard=True,
            one_time_keyboard=True,
        )

        await state.set_state(ComplaintStates.waiting_anonymous_choice)
        await message.answer(
            "Надіслати скаргу анонімно чи з іменем?",
            reply_markup=keyboard,
        )
        return

    if choice in {"пропозиція", "suggestion"}:
        await state.update_data(kind="suggestion", anonymous=False)
        await state.set_state(ComplaintStates.waiting_text)
        await message.answer(
            "Опиши, будь ласка, свою пропозицію:",
        )
        return

    await message.answer(
        "Оберіть «👤 Скарга» або «👤 Пропозиція», або натисніть «❌ Скасувати»."
    )


@router.message(ComplaintStates.waiting_anonymous_choice)
async def complaint_anonymous_choice(
    message: Message,
    state: FSMContext,
    role: str,
) -> None:
    text = _normalize_text(message.text)
    if text in {"❌ Скасувати", "/cancel"}:
        await state.clear()
        await message.answer(
            "Дію скасовано.",
            reply_markup=main_menu_keyboard(is_admin=(role == Role.ADMIN)),
        )
        return

    if text in {"Анонімно", "анонімно"}:
        await state.update_data(anonymous=True)
        await state.set_state(ComplaintStates.waiting_text)
        await message.answer("Опиши свою скаргу. Вчитель не побачить твого імені.")
        return

    if text in {"З іменем", "з іменем"}:
        await state.update_data(anonymous=False)
        await state.set_state(ComplaintStates.waiting_text)
        await message.answer("Опиши свою скаргу. Вчитель побачить твоє ім'я.")
        return

    await message.answer(
        "Вибери «Анонімно» або «З іменем», або натисни «❌ Скасувати»."
    )


@router.message(ComplaintStates.waiting_text)
async def complaint_enter_text(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    text = _normalize_text(message.text)
    if text in {"❌ Скасувати", "/cancel"}:
        await state.clear()
        await message.answer(
            "Дію скасовано.",
            reply_markup=main_menu_keyboard(is_admin=(role == Role.ADMIN)),
        )
        return

    if not text:
        await message.answer("Текст не може бути порожнім. Спробуй ще раз.")
        return

    data = await state.get_data()
    kind = data.get("kind") or "complaint"
    anonymous = bool(data.get("anonymous", kind != "suggestion"))

    user = await _get_active_user(session, message.from_user.id)

    complaint = Complaint(
        user_id=None if anonymous or not user else user.id,
        text=text,
        complaint_type="complaint" if kind == "complaint" else "suggestion",
    )
    session.add(complaint)
    await session.commit()

    cfg = get_config()

    if kind == "complaint":
        tag = "#Скарга"
    else:
        tag = "#Пропозиція"

    if anonymous or not user:
        log_text = (
            f"{tag} (анонімно)\n"
            f"ID: <code>{message.from_user.id}</code>\n\n"
            f"Текст:\n"
            f"{text}"
        )
    else:
        log_text = (
            f"{tag}\n"
            f"Від: <b>{user.last_name} {user.first_name}</b>\n "
            f"ID: <code>{message.from_user.id}</code>\n\n"
            f"Текст:\n"
            f"{text}"
        )

    feedback_chat_id = cfg.feedback_chat_id or cfg.log_chat_id

    sent = False
    if feedback_chat_id:
        try:
            await message.bot.send_message(
                chat_id=feedback_chat_id,
                text=log_text,
                reply_markup=build_feedback_action_markup(
                    user_id=message.from_user.id,
                    complaint_id=complaint.id,
                ),
            )
            sent = True
        except Exception:
            logging.exception(
                "Complaint log send failed for FEEDBACK_CHAT_ID=%s",
                feedback_chat_id,
            )

    if not sent:
        fallback_ids = [chat_id for chat_id in [cfg.admin_id, *cfg.admin_ids] if chat_id]
        for admin_id in fallback_ids:
            try:
                await message.bot.send_message(
                    chat_id=admin_id,
                    text=(
                        "⚠️ Не вдалося відправити лог скарги до LOG_CHAT_ID. "
                        "Нижче текст повідомлення:\n\n"
                        f"{log_text}"
                    ),
                    reply_markup=build_feedback_action_markup(
                        user_id=message.from_user.id,
                        complaint_id=complaint.id,
                    ),
                )
                sent = True
                break
            except Exception:
                logging.exception("Complaint fallback send failed for admin_id=%s", admin_id)

    if not sent:
        logging.warning(
            "Complaint was saved but no log message was delivered. user_id=%s, kind=%s",
            message.from_user.id,
            kind,
        )

    await state.clear()

    if kind == "complaint":
        await message.answer(
            "Дякую, твоя скарга надіслана вчителю.",
            reply_markup=main_menu_keyboard(is_admin=(role == Role.ADMIN)),
        )
    else:
        await message.answer(
            "Дякую, твоя пропозиція надіслана вчителю.",
            reply_markup=main_menu_keyboard(is_admin=(role == Role.ADMIN)),
        )
