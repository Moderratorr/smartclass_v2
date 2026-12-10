from datetime import datetime, date, timezone
from pathlib import Path
import shutil

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    BufferedInputFile,
)
from sqlalchemy import Select, func, select, or_
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_config
from ..database.crud import (
    add_transaction,
    add_points,
    create_subject,
    create_user,
    delete_subject_by_id,
    get_active_ban_for_user,
    get_all_subjects,
    get_or_create_class_fund,
    get_or_create_student,
    get_ratings_monthly,
    get_ratings_semester,
    get_user_by_telegram_id,
    get_user_transactions,
    create_temp_ban,
    update_streak_after_grade,
    get_recent_students_for_admin,
    search_students_by_name,
    get_reason_templates,
    create_reason_template,
    delete_reason_template,
    get_active_promo,
    create_promo,
    create_parent_token,
    get_monthly_rating_for_export,
    get_rating_by_subject,
    get_student_report,
    get_all_achievements,
    reset_user_progress_and_history,
)
from ..rewards import calculate_grade_reward
from ..database.models import (
    ClassFund,
    Complaint,
    Grade,
    Purchase,
    ShopItem,
    Subject,
    User,
)
from ..database.models import ReasonTemplate, PromoPeriod, ParentToken
from ..keyboards.buttons import (
    admin_menu_keyboard,
    admin_other_keyboard,
    admin_shop_item_keyboard,
    cancel_keyboard,
    main_menu_keyboard,
    subject_manage_keyboard,
    subjects_keyboard,
    stats_menu_keyboard,
    stats_reset_confirm_keyboard,
    quick_student_keyboard,
    reason_templates_keyboard,
    student_search_keyboard,
    parent_link_keyboard,
)
from ..middlewares.auth import Role


class AddPointsStates(StatesGroup):
    waiting_for_student_id = State()
    waiting_for_points = State()
    waiting_for_reason = State()


class AdminTransferStates(StatesGroup):
    waiting_target_choice = State()


class AdminShopAddStates(StatesGroup):
    waiting_name = State()
    waiting_description = State()
    waiting_price = State()
    waiting_quantity = State()
    waiting_type = State()
    waiting_confirm = State()


class AdminShopEditStates(StatesGroup):
    waiting_name = State()
    waiting_description = State()
    waiting_price = State()
    waiting_quantity = State()
    waiting_type = State()
    waiting_confirm = State()


class BroadcastStates(StatesGroup):
    waiting_type = State()
    waiting_message_text = State()
    waiting_hw_subject = State()
    waiting_hw_text = State()
    waiting_poll_question = State()
    waiting_poll_options = State()


class SubjectManageStates(StatesGroup):
    waiting_action = State()
    waiting_add_name = State()
    waiting_delete_id = State()
    waiting_command = State()


class FundAdjustStates(StatesGroup):
    waiting_confirm = State()


class PromoStates(StatesGroup):
    waiting_name = State()
    waiting_discount = State()
    waiting_dates = State()


class StudentReportStates(StatesGroup):
    waiting_student = State()


class ParentLinkStates(StatesGroup):
    waiting_student = State()


class RatingBySubjectStates(StatesGroup):
    waiting_subject_name = State()


class FeedbackReplyStates(StatesGroup):
    waiting_user_id = State()
    waiting_message = State()


class DirectMessageStates(StatesGroup):
    waiting_target = State()
    waiting_message = State()


router = Router(name="admin")


def _ensure_admin(role: str) -> bool:
    return role == Role.ADMIN


async def _get_all_active_students(session: AsyncSession) -> list[User]:
    stmt: Select[tuple[User]] = select(User).where(
        User.role == "student",
        User.status == "active",
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


@router.message(F.text == "Статистика")
async def stats_menu(
    message: Message,
    role: str,
) -> None:
    """Головне меню статистики для адміна."""
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    await message.answer(
        "Оберіть розділ статистики:",
        reply_markup=stats_menu_keyboard(),
    )


@router.message(F.text == "Інше")
async def admin_other_menu(
    message: Message,
    role: str,
) -> None:
    """Підменю «Інше»: перекази, рейтинг, експорт, промо, посилання для батьків."""
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return
    await message.answer(
        "Обери дію:",
        reply_markup=admin_other_keyboard(),
    )


@router.message(F.text == "⬅️ Назад до адмін-меню")
async def admin_back_to_menu(
    message: Message,
    state: FSMContext,
    role: str,
) -> None:
    """Повернення з підменю «Інше» до головного адмін-меню."""
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return
    await state.clear()
    await message.answer(
        "Адмін-панель.",
        reply_markup=admin_menu_keyboard(),
    )


@router.message(F.text.in_(["Додати очки ✏️", "Нарахувати очки"]))
async def add_points_start(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    admin_user = await get_user_by_telegram_id(session, message.from_user.id)
    recent = list(await get_recent_students_for_admin(session, admin_user.id, limit=10)) if admin_user else []
    await state.set_state(AddPointsStates.waiting_for_student_id)
    await message.answer(
        "Введи <b>Telegram ID</b> учня або <b>частину ПІБ</b> для пошуку. Або натисни кнопку нижче:",
        reply_markup=cancel_keyboard(),
    )
    if recent:
        kb = quick_student_keyboard(recent)
        if kb:
            await message.answer("Швидкий вибір учня:", reply_markup=kb)


@router.message(AddPointsStates.waiting_for_student_id)
async def add_points_student_id(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    text = (message.text or "").strip()
    if not text:
        return

    if text.isdigit():
        telegram_id = int(text)
        user = await get_user_by_telegram_id(session, telegram_id)
        if not user or user.role != "student" or user.status != "active":
            await message.answer("Користувача з таким Telegram ID не знайдено або він не учень.")
            return
        await state.update_data(target_user_id=user.id)
        await state.set_state(AddPointsStates.waiting_for_points)
        await message.answer("Скільки очок додати (може бути відʼємне число)?")
        return

    students = list(await search_students_by_name(session, text, limit=20))
    if not students:
        await message.answer("За ПІБ нікого не знайдено. Спробуй інший запит або введи Telegram ID.")
        return
    if len(students) == 1:
        await state.update_data(target_user_id=students[0].id)
        await state.set_state(AddPointsStates.waiting_for_points)
        await message.answer(
            f"Знайдено: {students[0].last_name} {students[0].first_name}. Скільки очок додати?"
        )
        return
    kb = student_search_keyboard(students)
    if kb:
        await message.answer("Обери учня зі списку:", reply_markup=kb)


@router.message(AddPointsStates.waiting_for_points)
async def add_points_amount(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    try:
        delta = int((message.text or "").strip())
    except ValueError:
        await message.answer("Введи ціле число очок (може бути зі знаком).")
        return

    await state.update_data(delta=delta)
    await state.set_state(AddPointsStates.waiting_for_reason)
    templates = list(await get_reason_templates(session))
    if templates:
        kb = reason_templates_keyboard(templates)
        if kb:
            await message.answer("Обери причину або введи свій текст:", reply_markup=kb)
            return
    await message.answer("Вкажи причину нарахування/зняття очок.")


@router.message(AddPointsStates.waiting_for_reason)
async def add_points_reason(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
    bot: Bot,
) -> None:
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    data = await state.get_data()
    target_user_id = data.get("target_user_id")
    delta = data.get("delta")
    reason = (message.text or "").strip()

    if not target_user_id or delta is None:
        await message.answer("Сталася помилка стану. Спробуй почати спочатку.")
        await state.clear()
        return

    user = await session.get(User, target_user_id)
    if not user:
        await message.answer("Учня не знайдено.")
        await state.clear()
        return

    admin_user = await get_user_by_telegram_id(session, message.from_user.id)
    await add_transaction(
        session=session,
        user=user,
        gold_change=0.0,
        points_change=float(delta),
        type="admin",
        description=reason or "Нарахування очок",
        confirmed_by=admin_user,
        update_balance=True,
    )

    cfg = get_config()
    sign = "+" if delta >= 0 else ""
    admin_name = f"{admin_user.last_name} {admin_user.first_name}" if admin_user else "Адмін"
    log_text = (
        f"#Очки_окремо\n"
        f"Виконавець: <b>{admin_name}</b> (tg id: <code>{message.from_user.id}</code>)\n"
        f"Учень: <b>{user.last_name} {user.first_name}</b>\n"
        f"Зміна: <b>{sign}{delta}</b> очок\n"
    )
    if reason:
        log_text += f"Опис: {reason}"
    try:
        await bot.send_message(chat_id=cfg.log_chat_id, text=log_text)
    except Exception:
        pass
    try:
        student_msg = (
            f"Твої очки змінено на {sign}{delta}.\n"
            "Золото не змінювалось."
        )
        if reason:
            student_msg += f"\nПричина: {reason}"
        await bot.send_message(chat_id=user.telegram_id, text=student_msg)
    except Exception:
        pass

    await message.answer(
        f"Готово! Учню <b>{user.last_name} {user.first_name}</b> нараховано {delta} очок.\n"
        f"Причина: {reason or '—'}",
        reply_markup=admin_menu_keyboard(),
    )
    await state.clear()


@router.callback_query(F.data.startswith("quick_give:"))
async def quick_give_callback(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await callback.answer("Недостатньо прав.", show_alert=True)
        return
    try:
        _, user_id_str = callback.data.split(":", 1)
        target_user_id = int(user_id_str)
    except (ValueError, AttributeError):
        await callback.answer("Некоректні дані.", show_alert=True)
        return
    await state.update_data(target_user_id=target_user_id)
    await state.set_state(AddPointsStates.waiting_for_points)
    await callback.message.answer("Скільки очок додати (може бути відʼємне число)?")
    await callback.answer()


@router.callback_query(F.data.startswith("select_student:"))
async def select_student_callback(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await callback.answer("Недостатньо прав.", show_alert=True)
        return
    try:
        _, user_id_str = callback.data.split(":", 1)
        target_user_id = int(user_id_str)
    except (ValueError, AttributeError):
        await callback.answer("Некоректні дані.", show_alert=True)
        return
    await state.update_data(target_user_id=target_user_id)
    await state.set_state(AddPointsStates.waiting_for_points)
    await callback.message.answer("Скільки очок додати (може бути відʼємне число)?")
    await callback.answer()


@router.callback_query(F.data.startswith("reason_tpl:"))
async def reason_tpl_callback(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    role: str,
    bot: Bot,
) -> None:
    if not _ensure_admin(role):
        await callback.answer("Недостатньо прав.", show_alert=True)
        return
    try:
        _, tpl_id_str = callback.data.split(":", 1)
        tpl_id = int(tpl_id_str)
    except (ValueError, AttributeError):
        await callback.answer("Некоректні дані.", show_alert=True)
        return
    tpl = await session.get(ReasonTemplate, tpl_id)
    if not tpl:
        await callback.answer("Шаблон не знайдено.", show_alert=True)
        return
    data = await state.get_data()
    target_user_id = data.get("target_user_id")
    delta = data.get("delta")
    if not target_user_id or delta is None:
        await callback.answer("Стан втрачено. Почни спочатку.", show_alert=True)
        await state.clear()
        return
    user = await session.get(User, target_user_id)
    if not user:
        await callback.answer("Учня не знайдено.", show_alert=True)
        await state.clear()
        return
    admin_user = await get_user_by_telegram_id(session, callback.from_user.id)
    await add_transaction(
        session=session,
        user=user,
        gold_change=0.0,
        points_change=float(delta),
        type="admin",
        description=tpl.text or "Нарахування очок",
        confirmed_by=admin_user,
        update_balance=True,
    )
    cfg = get_config()
    sign = "+" if delta >= 0 else ""
    admin_name = f"{admin_user.last_name} {admin_user.first_name}" if admin_user else "Адмін"
    log_text = (
        f"#Очки_окремо\n"
        f"Виконавець: <b>{admin_name}</b> (tg id: <code>{callback.from_user.id}</code>)\n"
        f"Учень: <b>{user.last_name} {user.first_name}</b>\n"
        f"Зміна: <b>{sign}{delta}</b> очок\n"
    )
    if tpl.text:
        log_text += f"Опис: {tpl.text}"
    try:
        await bot.send_message(chat_id=cfg.log_chat_id, text=log_text)
    except Exception:
        pass
    try:
        student_msg = (
            f"Твої очки змінено на {sign}{delta}.\n"
            "Золото не змінювалось."
        )
        if tpl.text:
            student_msg += f"\nПричина: {tpl.text}"
        await bot.send_message(chat_id=user.telegram_id, text=student_msg)
    except Exception:
        pass
    await callback.message.answer(
        f"Готово! Учню <b>{user.last_name} {user.first_name}</b> нараховано {delta} очок.\n"
        f"Причина: {tpl.text}",
        reply_markup=admin_menu_keyboard(),
    )
    await state.clear()
    await callback.answer()


@router.message(F.text == "Оголошення 📢")
async def announcements(message: Message, state: FSMContext, role: str) -> None:
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    await state.clear()
    await message.answer(
        "Тут у майбутньому будуть оголошення для класу.",
        reply_markup=admin_menu_keyboard(),
    )


async def _finalize_transfer(
    bot: Bot,
    session: AsyncSession,
    admin_telegram_id: int,
    target: User,
    amount: float,
    description: str,
    mode: str,
    silent: bool = False,
) -> None:
    """Завершити операцію /give або /karma для конкретного учня."""
    cfg = get_config()

    admin_user = await get_user_by_telegram_id(session, admin_telegram_id)

    description = description or ""

    if mode == "give":
        gold_change = amount
        points_change = amount
        tx_type = "admin"
        hashtag = "#Нарахування" if amount >= 0 else "#Списання"
    else:  # karma
        gold_change = 0.0
        points_change = amount
        tx_type = "karma"
        hashtag = "#Очки_окремо"

    await add_transaction(
        session=session,
        user=target,
        gold_change=gold_change,
        points_change=points_change,
        type=tx_type,
        description=description,
        confirmed_by=admin_user,
        update_balance=True,
    )

    sign = "+" if amount >= 0 else ""

    # Повідомлення в LOG_CHAT_ID
    admin_name = f"{admin_user.last_name} {admin_user.first_name}" if admin_user else "Адмін"
    log_text = (
        f"{hashtag}\n"
        f"Виконавець: <b>{admin_name}</b> (tg id: <code>{admin_telegram_id}</code>)\n"
        f"Учень: <b>{target.last_name} {target.first_name}</b>\n"
        f"Зміна: <b>{sign}{amount}</b>\n"
        f"Тип: <code>{tx_type}</code>\n"
    )
    if silent:
        log_text += "Режим: <b>silent</b> (учню не надсилалось повідомлення)\n"
    if description:
        log_text += f"Опис: {description}"

    if cfg.log_chat_id:
        try:
            await bot.send_message(chat_id=cfg.log_chat_id, text=log_text)
        except Exception:
            pass

    # Повідомлення учню (якщо не silent)
    if not silent:
        try:
            if mode == "give":
                text = (
                    f"Твій баланс змінено на {sign}{amount}.\n"
                    f"Золото: {sign}{amount}, очки: {sign}{amount}."
                )
            else:
                text = (
                    f"Твої очки змінено на {sign}{amount}.\n"
                    "Золото не змінювалось."
                )
            if description:
                text += f"\nПричина: {description}"

            await bot.send_message(chat_id=target.telegram_id, text=text)
        except Exception:
            # Якщо не вдалося надіслати повідомлення учню, ігноруємо
            pass


def _parse_transfer_command(text: str) -> tuple[float, str, str]:
    """Парсинг команд /give та /karma.

    Повертає: (amount, surname, description)
    """
    parts = text.split(maxsplit=1)
    if len(parts) < 2:
        raise ValueError

    args = parts[1]
    arg_parts = args.split(maxsplit=2)
    if len(arg_parts) < 2:
        raise ValueError

    amount_str, surname = arg_parts[0], arg_parts[1]
    try:
        amount = float(amount_str)
    except ValueError as exc:
        raise ValueError from exc

    description = arg_parts[2] if len(arg_parts) == 3 else ""
    return amount, surname, description


async def _find_students_by_surname(
    session: AsyncSession,
    surname_query: str,
) -> list[User]:
    """Пошук тільки активних учнів за прізвищем або іменем."""
    stmt: Select[tuple[User]] = select(User).where(
        or_(
            User.last_name.ilike(f"%{surname_query}%"),
            User.first_name.ilike(f"%{surname_query}%"),
        ),
        User.role == "student",
        User.status == "active",
    )
    result = await session.execute(stmt)
    return result.scalars().all()


def _build_candidates_keyboard(candidates: list[User]) -> InlineKeyboardMarkup:
    buttons: list[list[InlineKeyboardButton]] = []
    for u in candidates:
        text = f"{u.last_name} {u.first_name} (id {u.id})"
        buttons.append(
            [
                InlineKeyboardButton(
                    text=text,
                    callback_data=f"select_target:{u.id}",
                )
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=buttons)


@router.message(Command("give"))
async def cmd_give(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    try:
        amount, surname, description = _parse_transfer_command(message.text or "")
    except ValueError:
        await message.answer("Формат: <code>/give &lt;сума&gt; &lt;прізвище&gt; [опис]</code>")
        return

    candidates = await _find_students_by_surname(session, surname)

    if not candidates:
        await message.answer("Учнів з таким прізвищем не знайдено.")
        return

    if len(candidates) == 1:
        await _finalize_transfer(
            bot=message.bot,
            session=session,
            admin_telegram_id=message.from_user.id,
            target=candidates[0],
            amount=amount,
            description=description,
            mode="give",
            silent=False,
        )
        await message.answer("Операцію виконано.")
        return

    # Кілька співпадінь — просимо вибрати конкретного учня
    await state.set_state(AdminTransferStates.waiting_target_choice)
    await state.update_data(
        transfer={
            "mode": "give",
            "amount": amount,
            "description": description,
            "silent": False,
        }
    )

    await message.answer(
        "Знайдено кілька учнів з таким прізвищем. Обери потрібного:",
        reply_markup=_build_candidates_keyboard(candidates),
    )


@router.message(Command("karma"))
async def cmd_karma(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    try:
        amount, surname, description = _parse_transfer_command(message.text or "")
    except ValueError:
        await message.answer("Формат: <code>/karma &lt;сума&gt; &lt;прізвище&gt; [опис]</code>")
        return

    candidates = await _find_students_by_surname(session, surname)

    if not candidates:
        await message.answer("Учнів з таким прізвищем не знайдено.")
        return

    if len(candidates) == 1:
        await _finalize_transfer(
            bot=message.bot,
            session=session,
            admin_telegram_id=message.from_user.id,
            target=candidates[0],
            amount=amount,
            description=description,
            mode="karma",
            silent=False,
        )
        await message.answer("Операцію виконано.")
        return

    # Кілька співпадінь — просимо вибрати конкретного учня
    await state.set_state(AdminTransferStates.waiting_target_choice)
    await state.update_data(
        transfer={
            "mode": "karma",
            "amount": amount,
            "description": description,
            "silent": False,
        }
    )
@router.message(Command("sgive"))
async def cmd_sgive(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    """Тиха версія /give: змінює баланс, але не повідомляє учня."""
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    try:
        amount, surname, description = _parse_transfer_command(message.text or "")
    except ValueError:
        await message.answer("Формат: <code>/sgive &lt;сума&gt; &lt;прізвище&gt; [опис]</code>")
        return

    candidates = await _find_students_by_surname(session, surname)
    if not candidates:
        await message.answer("Учнів з таким прізвищем не знайдено.")
        return

    if len(candidates) == 1:
        await _finalize_transfer(
            bot=message.bot,
            session=session,
            admin_telegram_id=message.from_user.id,
            target=candidates[0],
            amount=amount,
            description=description,
            mode="give",
            silent=True,
        )
        await message.answer("Операцію виконано (silent).")
        return

    await state.set_state(AdminTransferStates.waiting_target_choice)
    await state.update_data(
        transfer={
            "mode": "give",
            "amount": amount,
            "description": description,
            "silent": True,
        }
    )
    await message.answer(
        "Знайдено кілька учнів з таким прізвищем. Обери потрібного:",
        reply_markup=_build_candidates_keyboard(candidates),
    )


    await message.answer(
        "Знайдено кілька учнів з таким прізвищем. Обери потрібного:",
        reply_markup=_build_candidates_keyboard(candidates),
    )


@router.message(Command("wgive"))
async def cmd_world_give(
    message: Message,
    session: AsyncSession,
    role: str,
) -> None:
    """Нарахувати золото та очки всім активним учням.

    Формат: /wgive <сума> [опис]
    Приклад: /wgive 2 За участь у вікторині
    """
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    parts = (message.text or "").split(maxsplit=2)
    if len(parts) < 2:
        await message.answer(
            "Формат: <code>/wgive &lt;сума&gt; [опис]</code>\n"
            "Наприклад: <code>/wgive 2 За участь у вікторині</code>."
        )
        return

    amount_text = parts[1].replace(",", ".")
    try:
        amount = float(amount_text)
    except ValueError:
        await message.answer("Сума має бути числом (може бути відʼємною).")
        return

    description = parts[2].strip() if len(parts) == 3 else ""

    students = await _get_all_active_students(session)
    if not students:
        await message.answer("Немає активних учнів для нарахування.")
        return

    admin_user = await get_user_by_telegram_id(session, message.from_user.id)

    for u in students:
        await add_transaction(
            session=session,
            user=u,
            gold_change=amount,
            points_change=amount,
            type="admin",
            description=description or "Групове нарахування",
            confirmed_by=admin_user,
            update_balance=True,
        )

        # Повідомляємо учня (ігноруємо помилки доставки)
        try:
            sign = "+" if amount >= 0 else ""
            text = (
                f"Твій баланс змінено на {sign}{amount}.\n"
                f"Золото: {sign}{amount}, очки: {sign}{amount}."
            )
            if description:
                text += f"\nПричина: {description}"
            await message.bot.send_message(chat_id=u.telegram_id, text=text)
        except Exception:
            pass

    # Лог у службовий чат
    cfg = get_config()
    admin_name = f"{admin_user.last_name} {admin_user.first_name}" if admin_user else "Адмін"
    sign = "+" if amount >= 0 else ""
    log_text = (
        "#Групове_нарахування\n"
        f"Виконавець: <b>{admin_name}</b> (tg id: <code>{message.from_user.id}</code>)\n"
        f"Кількість учнів: <b>{len(students)}</b>\n"
        f"Зміна на учня: <b>{sign}{amount}</b> золота і очок\n"
    )
    if description:
        log_text += f"Опис: {description}"
    try:
        await message.bot.send_message(chat_id=cfg.log_chat_id, text=log_text)
    except Exception:
        pass

    await message.answer(
        f"Готово. Нараховано {amount:+g} золота та очок "
        f"{len(students)} активним учням."
    )


@router.message(Command("wkarma"))
async def cmd_world_karma(
    message: Message,
    session: AsyncSession,
    role: str,
) -> None:
    """Нарахувати (або зняти) лише очки всім активним учням.

    Формат: /wkarma <сума> [опис]
    Приклад: /wkarma 1 Похвала за дисципліну
    """
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    parts = (message.text or "").split(maxsplit=2)
    if len(parts) < 2:
        await message.answer(
            "Формат: <code>/wkarma &lt;сума&gt; [опис]</code>\n"
            "Наприклад: <code>/wkarma 1 Похвала за дисципліну</code>."
        )
        return

    amount_text = parts[1].replace(",", ".")
    try:
        amount = float(amount_text)
    except ValueError:
        await message.answer("Сума має бути числом (може бути відʼємною).")
        return

    description = parts[2].strip() if len(parts) == 3 else ""

    students = await _get_all_active_students(session)
    if not students:
        await message.answer("Немає активних учнів для нарахування.")
        return

    admin_user = await get_user_by_telegram_id(session, message.from_user.id)

    for u in students:
        await add_transaction(
            session=session,
            user=u,
            gold_change=0.0,
            points_change=amount,
            type="karma",
            description=description or "Групове нарахування очок",
            confirmed_by=admin_user,
            update_balance=True,
        )

        try:
            sign = "+" if amount >= 0 else ""
            text = (
                f"Твої очки змінено на {sign}{amount}.\n"
                "Золото не змінювалось."
            )
            if description:
                text += f"\nПричина: {description}"
            await message.bot.send_message(chat_id=u.telegram_id, text=text)
        except Exception:
            pass

    # Лог у службовий чат
    cfg = get_config()
    admin_name = f"{admin_user.last_name} {admin_user.first_name}" if admin_user else "Адмін"
    sign = "+" if amount >= 0 else ""
    log_text = (
        "#Групове_нарахування_очок\n"
        f"Виконавець: <b>{admin_name}</b> (tg id: <code>{message.from_user.id}</code>)\n"
        f"Кількість учнів: <b>{len(students)}</b>\n"
        f"Зміна на учня: <b>{sign}{amount}</b> очок\n"
    )
    if description:
        log_text += f"Опис: {description}"
    try:
        await message.bot.send_message(chat_id=cfg.log_chat_id, text=log_text)
    except Exception:
        pass

    await message.answer(
        f"Готово. Нараховано {amount:+g} очок "
        f"{len(students)} активним учням."
    )


@router.callback_query(
    AdminTransferStates.waiting_target_choice,
    F.data.startswith("select_target:"),
)
async def select_target_callback(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await callback.answer("Недостатньо прав для цієї дії.", show_alert=True)
        return

    data = await state.get_data()
    transfer = data.get("transfer") or {}
    mode = transfer.get("mode")
    amount = transfer.get("amount")
    description = transfer.get("description", "")
    silent = bool(transfer.get("silent") or False)

    if mode not in {"give", "karma"} or amount is None:
        await callback.answer("Дані операції втрачено. Спробуй ще раз.", show_alert=True)
        await state.clear()
        return

    try:
        _, user_id_str = callback.data.split(":", 1)
        user_id = int(user_id_str)
    except (ValueError, AttributeError):
        await callback.answer("Некоректні дані.", show_alert=True)
        await state.clear()
        return

    target = await session.get(User, user_id)
    if not target:
        await callback.answer("Учня не знайдено.", show_alert=True)
        await state.clear()
        return

    await _finalize_transfer(
        bot=callback.bot,
        session=session,
        admin_telegram_id=callback.from_user.id,
        target=target,
        amount=float(amount),
        description=str(description or ""),
        mode=mode,
        silent=silent,
    )

    await state.clear()

    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=None)

    await callback.answer("Операцію виконано.")


@router.callback_query(F.data.startswith("approve_grade:"))
async def approve_grade_callback(
    callback: CallbackQuery,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await callback.answer("Недостатньо прав для цієї дії.", show_alert=True)
        return

    try:
        _, grade_id_str = callback.data.split(":", 1)
        grade_id = int(grade_id_str)
    except (ValueError, AttributeError):
        await callback.answer("Некоректні дані.", show_alert=True)
        return

    grade = await session.get(Grade, grade_id)
    if not grade:
        await callback.answer("Оцінку не знайдено.", show_alert=True)
        return

    if grade.status == "approved":
        await callback.answer("Цю оцінку вже підтверджено.", show_alert=True)
        return

    user = await session.get(User, grade.user_id)
    if not user:
        await callback.answer("Учня не знайдено.", show_alert=True)
        return

    gold_reward, points_reward = calculate_grade_reward(grade.grade)
    grade.gold_earned = gold_reward
    grade.points_earned = points_reward
    grade.status = "approved"

    admin_user = await get_user_by_telegram_id(session, callback.from_user.id)

    description = f"Оцінка {grade.grade} з {grade.subject}"

    await add_transaction(
        session=session,
        user=user,
        gold_change=gold_reward,
        points_change=points_reward,
        type="grade",
        description=description,
        confirmed_by=admin_user,
        update_balance=True,
    )

    await session.commit()

    # Серія днів з оцінками (навчальні дні, без вихідних)
    grade_date = (
        grade.created_at.date()
        if grade.created_at
        else datetime.now(timezone.utc).date()
    )
    await update_streak_after_grade(session, user, grade_date)

    # Повідомляємо учня
    try:
        sign = "+" if (gold_reward or points_reward) >= 0 else ""
        gold_text = f"{sign}{gold_reward}" if gold_reward else "0"
        points_text = f"{sign}{points_reward}" if points_reward else "0"
        await callback.bot.send_message(
            chat_id=user.telegram_id,
            text=(
                f"✅ Твою оцінку <b>{grade.grade}</b> з предмету <b>{grade.subject}</b> підтверджено.\n"
                f"Нараховано {gold_text} золота та {points_text} очок."
            ),
        )
    except Exception:
        pass

    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.message.edit_text(
            callback.message.html_text + "\n\n✅ Оцінку підтверджено."
        )

    await callback.answer("Оцінку підтверджено.")


@router.callback_query(F.data.startswith("reject_grade:"))
async def reject_grade_callback(
    callback: CallbackQuery,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await callback.answer("Недостатньо прав для цієї дії.", show_alert=True)
        return

    try:
        _, grade_id_str = callback.data.split(":", 1)
        grade_id = int(grade_id_str)
    except (ValueError, AttributeError):
        await callback.answer("Некоректні дані.", show_alert=True)
        return

    grade = await session.get(Grade, grade_id)
    if not grade:
        await callback.answer("Оцінку не знайдено.", show_alert=True)
        return

    if grade.status == "rejected":
        await callback.answer("Цю оцінку вже відхилено.", show_alert=True)
        return

    user = await session.get(User, grade.user_id)
    if not user:
        await callback.answer("Учня не знайдено.", show_alert=True)
        return

    grade.status = "rejected"
    await session.commit()

    # Повідомляємо учня
    try:
        await callback.bot.send_message(
            chat_id=user.telegram_id,
            text=(
                "❌ На жаль, твій запит на зарахування оцінки було відхилено.\n"
                "Якщо ти вважаєш, що це помилка — звернися до вчителя."
            ),
        )
    except Exception:
        pass

    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.message.edit_text(
            callback.message.html_text + "\n\n❌ Оцінку відхилено."
        )

    await callback.answer("Оцінку відхилено.")


@router.message(Command("add_item"))
async def add_item_start(
    message: Message,
    state: FSMContext,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    await state.set_state(AdminShopAddStates.waiting_name)
    await message.answer("Введи назву нового товару для магазину:")


@router.message(AdminShopAddStates.waiting_name)
async def add_item_name(
    message: Message,
    state: FSMContext,
) -> None:
    name = (message.text or "").strip()
    if not name:
        await message.answer("Назва не може бути порожньою. Спробуй ще раз.")
        return

    await state.update_data(name=name)
    await state.set_state(AdminShopAddStates.waiting_description)
    await message.answer("Опиши товар (короткий опис):")


@router.message(AdminShopAddStates.waiting_description)
async def add_item_description(
    message: Message,
    state: FSMContext,
) -> None:
    desc = (message.text or "").strip()
    await state.update_data(description=desc)
    await state.set_state(AdminShopAddStates.waiting_price)
    await message.answer(
        "Вкажи ціну товару в золоті (тільки число, наприклад 5 або 2.5):"
    )


@router.message(AdminShopAddStates.waiting_price)
async def add_item_price(
    message: Message,
    state: FSMContext,
) -> None:
    text = (message.text or "").replace(",", ".").strip()
    try:
        price = float(text)
    except ValueError:
        await message.answer("Ціна має бути числом. Спробуй ще раз.")
        return

    if price <= 0:
        await message.answer("Ціна має бути більшою за нуль.")
        return

    await state.update_data(price=price)
    await state.set_state(AdminShopAddStates.waiting_quantity)
    await message.answer(
        "Вкажи кількість (ціле число). Якщо товар безлімітний — введи 0:"
    )


@router.message(AdminShopAddStates.waiting_quantity)
async def add_item_quantity(
    message: Message,
    state: FSMContext,
) -> None:
    text = (message.text or "").strip()
    try:
        qty_val = int(text)
    except ValueError:
        await message.answer("Кількість має бути цілим числом. Спробуй ще раз.")
        return

    quantity: int | None
    if qty_val <= 0:
        quantity = None
    else:
        quantity = qty_val

    await state.update_data(quantity=quantity)
    await state.set_state(AdminShopAddStates.waiting_type)
    await message.answer(
        "Вкажи тип товару: <code>personal</code> (особистий) або <code>class</code> (для класу):"
    )


@router.message(AdminShopAddStates.waiting_type)
async def add_item_type(
    message: Message,
    state: FSMContext,
) -> None:
    item_type = (message.text or "").strip().lower()
    if item_type not in {"personal", "class"}:
        await message.answer(
            "Тип має бути або <code>personal</code>, або <code>class</code>. Спробуй ще раз."
        )
        return

    await state.update_data(item_type=item_type)

    data = await state.get_data()
    name = data.get("name")
    description = data.get("description")
    price = data.get("price")
    quantity = data.get("quantity")

    qty_text = "безліміт" if quantity is None else str(quantity)

    await state.set_state(AdminShopAddStates.waiting_confirm)
    await message.answer(
        "Підтвердь створення товару:\n"
        f"Назва: <b>{name}</b>\n"
        f"Опис: {description}\n"
        f"Ціна: <b>{price:.2f}</b> золота\n"
        f"Кількість: <b>{qty_text}</b>\n"
        f"Тип: <b>{item_type}</b>\n\n"
        "Якщо все вірно — напиши <b>так</b>. Будь-який інший текст — скасування."
    )


@router.message(AdminShopAddStates.waiting_confirm)
async def add_item_confirm(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        await state.clear()
        return

    text = (message.text or "").strip().lower()
    if text not in {"так", "yes", "y"}:
        await message.answer("Створення товару скасовано.")
        await state.clear()
        return

    data = await state.get_data()
    name = data.get("name")
    description = data.get("description") or ""
    price = float(data.get("price") or 0.0)
    quantity = data.get("quantity")
    item_type = data.get("item_type") or "personal"

    item = ShopItem(
        name=name,
        description=description,
        price=price,
        quantity=quantity,
        item_type=item_type,
        auto_confirm=False,
        is_active=True,
    )
    session.add(item)
    await session.commit()

    await message.answer(
        f"Товар <b>{name}</b> додано до магазину.",
        reply_markup=admin_menu_keyboard(),
    )
    await state.clear()


@router.message(Command("items"))
async def list_items(
    message: Message,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    stmt = select(ShopItem).order_by(ShopItem.item_type, ShopItem.name)
    result = await session.execute(stmt)
    items = list(result.scalars().all())

    if not items:
        await message.answer("У магазині поки немає товарів.")
        return

    lines: list[str] = ["Список товарів (ID | тип | назва | ціна | к-сть | статус):"]
    for item in items:
        status = "активний" if item.is_active else "прихований"
        qty_text = "∞" if item.quantity is None else str(item.quantity)
        lines.append(
            f"{item.id} | {item.item_type} | {item.name} | "
            f"{item.price:.2f} | {qty_text} | {status}"
        )

    lines.append("")
    lines.append(
        "Щоб детальніше керувати товаром (редагувати / видалити), "
        "використай команду: <code>/item</code>"
    )

    await message.answer("\n".join(lines))


@router.message(Command("item"))
async def item_detail(
    message: Message,
    session: AsyncSession,
    role: str,
) -> None:
    """Показати деталі конкретного товару з кнопками редагування/видалення."""
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    parts = (message.text or "").split(maxsplit=1)
    if len(parts) != 2 or not parts[1].isdigit():
        await message.answer("Формат: <code>/item &lt;ID&gt;</code>, наприклад: <code>/item 3</code>.")
        return

    item_id = int(parts[1])
    item = await session.get(ShopItem, item_id)
    if not item:
        await message.answer("Товар з таким ID не знайдено.")
        return

    status = "активний" if item.is_active else "прихований"
    qty_text = "безліміт" if item.quantity is None else str(item.quantity)
    text = (
        f"ID: <code>{item.id}</code>\n"
        f"Назва: <b>{item.name}</b>\n"
        f"Тип: <b>{item.item_type}</b>\n"
        f"Опис: {item.description}\n"
        f"Ціна: <b>{item.price:.2f}</b> золота\n"
        f"Кількість: <b>{qty_text}</b>\n"
        f"Статус: <b>{status}</b>"
    )
    await message.answer(text, reply_markup=admin_shop_item_keyboard(item.id))


@router.message(Command("fund"))
async def class_fund_adjust(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    """Змінити загальний баланс копілки класу.

    Формат: /fund <сума> [опис]
    Приклад: /fund 50 Поповнення від батьків
             /fund -10 Купили маркери
    """
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    parts = (message.text or "").split(maxsplit=2)
    if len(parts) < 2:
        await message.answer("Формат: <code>/fund &lt;сума&gt; [опис]</code>")
        return

    amount_text = parts[1].replace(",", ".")
    try:
        amount = float(amount_text)
    except ValueError:
        await message.answer("Сума має бути числом. Приклад: <code>/fund 10</code>")
        return

    if amount == 0:
        await message.answer("Сума не може бути 0.")
        return

    description = parts[2].strip() if len(parts) == 3 else ""

    await state.set_state(FundAdjustStates.waiting_confirm)
    await state.update_data(amount=amount, description=description)

    sign = "+" if amount > 0 else ""
    await message.answer(
        "Ти збираєшся змінити баланс копілки класу.\n"
        f"Сума зміни: <b>{sign}{amount:.2f}</b>\n"
        f"Опис: {description or 'немає'}\n\n"
        "Щоб підтвердити, напиши <b>так</b>. Будь-який інший текст — скасування."
    )


@router.callback_query(F.data.startswith("shop_delete:"))
async def shop_delete_callback(
    callback: CallbackQuery,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await callback.answer("Недостатньо прав для цієї дії.", show_alert=True)
        return

    try:
        _, item_id_str = callback.data.split(":", 1)
        item_id = int(item_id_str)
    except (ValueError, AttributeError):
        await callback.answer("Некоректні дані товару.", show_alert=True)
        return

    item = await session.get(ShopItem, item_id)
    if not item:
        await callback.answer("Товар не знайдено.", show_alert=True)
        return

    await session.delete(item)
    await session.commit()

    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.message.edit_text(callback.message.html_text + "\n\n❌ Товар видалено.")

    await callback.answer("Товар видалено.")


@router.message(F.text == "Нарахувати золото")
async def give_help(message: Message, role: str) -> None:
    """Підказка по команді /give для нарахування золота та очок."""
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    await message.answer(
        "Щоб нарахувати <b>золото та очки</b>, використовуй команду:\n"
        "<code>/give</code> - для 1 \n"
        "<code>/sgive</code> - для 1 (тихо, без повідомлення учню)\n"
        "<code>/wgive</code> - для всіх \n\n"
        "Приклади:\n"
        "<code>/give 3 Шевченко За активність на уроці</code>\n"
        "<code>/sgive 3 Шевченко Тихе нарахування</code>\n"
        "<code>/give -2 Іванов Запізнення</code>"
    )


@router.message(F.text == "Нарахувати очки")
async def karma_help(message: Message, role: str) -> None:
    """Підказка по команді /karma для нарахування тільки очок."""
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    await message.answer(
        "Щоб нарахувати або зняти <b>лише очки</b>, використовуй команду:\n"
        "<code>/karma</code> - для 1 \n"
        "<code>/wkarma</code> - для всіх \n\n"
        "Приклади:\n"
        "<code>/karma 5 Шевченко Похвала за поведінку</code>\n"
        "<code>/karma -3 Іванов Порушення правил</code>"
    )


@router.message(F.text == "Додати товар")
async def add_item_start_button(
    message: Message,
    state: FSMContext,
    role: str,
) -> None:
    await add_item_start(message, state, role)


@router.message(F.text == "Список товарів")
async def list_items_button(
    message: Message,
    session: AsyncSession,
    role: str,
) -> None:
    await list_items(message, session, role)


@router.message(F.text == "Перекази на копілку")
async def fund_help(message: Message, role: str, session: AsyncSession) -> None:
    """Пояснення по команді /fund для копілки класу."""
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    fund = await get_or_create_class_fund(session)
    balance = fund.balance or 0.0

    await message.answer(
        f"🏦 Поточний баланс копілки: <b>{balance:.2f}</b> золота.\n\n"
        "Щоб змінити баланс копілки, використовуй команду:\n"
        "<code>/fund &lt;сума&gt; [опис]</code>\n"
        "Наприклад:\n"
        "<code>/fund 50 Поповнення від батьків</code>\n"
        "<code>/fund -10 Купили маркери</code>\n\n"
        "Після цього бот попросить підтвердження перед застосуванням змін.",
        reply_markup=admin_other_keyboard(),
    )


@router.message(F.text == "Експорт рейтингу")
async def export_rating(
    message: Message,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return
    now = datetime.now(timezone.utc)
    year, month = now.year, now.month
    rows = list(await get_monthly_rating_for_export(session, year, month))
    if not rows:
        await message.answer(
            "Немає даних за поточний місяць для експорту.",
            reply_markup=admin_other_keyboard(),
        )
        return
    lines = ["ПІБ;Очки за місяць;Місце"]
    for idx, (u, pts) in enumerate(rows, start=1):
        name = f"{u.last_name or ''} {u.first_name or ''}".strip().replace(";", ",")
        lines.append(f"{name};{float(pts):.2f};{idx}")
    import io
    content = ("\n".join(lines)).encode("utf-8-sig")
    doc = BufferedInputFile(content, filename="rating_%04d-%02d.csv" % (year, month))
    await message.answer_document(
        document=doc,
        caption=f"Рейтинг за {year}-{month}",
        reply_markup=admin_other_keyboard(),
    )


@router.message(F.text == "Рейтинг за предметом")
async def rating_by_subject_start(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return
    subjects = await get_all_subjects(session)
    if not subjects:
        await message.answer("Немає жодного предмету. Додай предмети в розділі «Предмети».")
        return
    lines = ["📚 <b>Рейтинг за предметом</b>\nНапиши назву предмету зі списку:\n"]
    for s in subjects:
        lines.append(f"• {s.name}")
    await message.answer("\n".join(lines))
    await state.set_state(RatingBySubjectStates.waiting_subject_name)


@router.message(RatingBySubjectStates.waiting_subject_name)
async def rating_by_subject_show(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        return
    subject_name = (message.text or "").strip()
    if not subject_name:
        return
    if subject_name == "❌ Скасувати":
        await state.clear()
        await message.answer("Скасовано.", reply_markup=admin_other_keyboard())
        return
    rows = list(await get_rating_by_subject(session, subject_name))
    await state.clear()
    if not rows:
        await message.answer(
            f"За предметом «{subject_name}» немає підтверджених оцінок або предмет не знайдено.",
            reply_markup=admin_other_keyboard(),
        )
        return
    lines = [f"📚 Рейтинг за предметом <b>{subject_name}</b>:", ""]
    for idx, (u, pts) in enumerate(rows, start=1):
        lines.append(f"{idx}. {u.last_name} {u.first_name} — {float(pts):.1f} очок")
    await message.answer("\n".join(lines), reply_markup=admin_other_keyboard())


@router.message(F.text == "Звіт по учню")
async def student_report_start(
    message: Message,
    state: FSMContext,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return
    await state.set_state(StudentReportStates.waiting_student)
    await message.answer(
        "Введи Telegram ID учня або частину ПІБ для пошуку:",
        reply_markup=cancel_keyboard(),
    )


@router.message(StudentReportStates.waiting_student)
async def student_report_show(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        return
    text = (message.text or "").strip()
    if not text:
        return
    if text == "❌ Скасувати":
        await state.clear()
        await message.answer("Скасовано.", reply_markup=admin_menu_keyboard())
        return
    user = None
    if text.isdigit():
        user = await get_user_by_telegram_id(session, int(text))
        if user and user.status != "active":
            await message.answer(
                "Користувача з таким ID не знайдено серед активних учнів (можливо, його видалено з класу)."
            )
            return
    else:
        students = list(await search_students_by_name(session, text, limit=1))
        if students:
            user = students[0]
    if not user:
        await message.answer(
            "Учня не знайдено. Перевір Telegram ID або введи частину прізвища/імені активного учня."
        )
        return
    try:
        report = await get_student_report(session, user)
    except Exception as e:
        await message.answer(
            f"Помилка при формуванні звіту. Спробуй пізніше або перевір дані учня.\n(Технічно: {e!r})",
            reply_markup=admin_menu_keyboard(),
        )
        await state.clear()
        return
    lines = [
        f"👤 <b>{user.last_name} {user.first_name}</b> (tg id: {user.telegram_id})",
        f"💰 Золото: {report['total_gold']:.2f}",
        f"⭐ Очки: {report['total_points']:.2f}",
        f"📋 Транзакцій: {report['transactions_count']}",
        "",
        "📚 Оцінки по предметах:",
    ]
    grades_by_subject = report.get("grades_by_subject") or {}
    for subject, grades in grades_by_subject.items():
        g_list = [str(g.grade) for g in (grades or [])[:10]]
        lines.append(f"  • {subject}: {', '.join(g_list)}")
    if not grades_by_subject:
        lines.append("  (немає підтверджених оцінок)")
    await state.clear()
    await message.answer("\n".join(lines), reply_markup=admin_menu_keyboard())


@router.message(F.text == "Промо-тиждень")
async def promo_start(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return
    await state.set_state(PromoStates.waiting_name)
    await message.answer(
        "Введи назву промо (наприклад: «Знижка 10%»):",
        reply_markup=cancel_keyboard(),
    )


@router.message(PromoStates.waiting_name)
async def promo_name(
    message: Message,
    state: FSMContext,
    role: str,
) -> None:
    if not _ensure_admin(role):
        return
    if (message.text or "").strip() == "❌ Скасувати":
        await state.clear()
        await message.answer("Скасовано.", reply_markup=admin_other_keyboard())
        return
    await state.update_data(promo_name=(message.text or "").strip())
    await state.set_state(PromoStates.waiting_discount)
    await message.answer("Введи відсоток знижки (число від 0 до 100, наприклад: 15):")


@router.message(PromoStates.waiting_discount)
async def promo_discount(
    message: Message,
    state: FSMContext,
    role: str,
) -> None:
    if not _ensure_admin(role):
        return
    if (message.text or "").strip() == "❌ Скасувати":
        await state.clear()
        await message.answer("Скасовано.", reply_markup=admin_other_keyboard())
        return
    try:
        pct = float((message.text or "").strip())
        if not 0 <= pct <= 100:
            raise ValueError("out of range")
    except ValueError:
        await message.answer("Введи число від 0 до 100.")
        return
    await state.update_data(promo_discount=pct)
    await state.set_state(PromoStates.waiting_dates)
    await message.answer(
        "Введи дати початку та кінця через пробіл у форматі РРРР-ММ-ДД (наприклад: 2025-03-01 2025-03-07):"
    )


@router.message(PromoStates.waiting_dates)
async def promo_dates(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        return
    if (message.text or "").strip() == "❌ Скасувати":
        await state.clear()
        await message.answer("Скасовано.", reply_markup=admin_other_keyboard())
        return
    parts = (message.text or "").strip().split()
    if len(parts) != 2:
        await message.answer("Потрібно два значення: дата початку та дата кінця (РРРР-ММ-ДД).")
        return
    try:
        from datetime import datetime as dt
        start = dt.strptime(parts[0], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        end = dt.strptime(parts[1], "%Y-%m-%d").replace(hour=23, minute=59, second=59, tzinfo=timezone.utc)
    except ValueError:
        await message.answer("Невірний формат дат. Використовуй РРРР-ММ-ДД.")
        return
    data = await state.get_data()
    name = data.get("promo_name", "Промо")
    discount = data.get("promo_discount", 0)
    await create_promo(session, name, discount, start, end)
    await state.clear()
    await message.answer(
        f"Промо «{name}» ({discount}% знижки) створено на період {parts[0]} — {parts[1]}.",
        reply_markup=admin_other_keyboard(),
    )


@router.message(F.text == "Посилання для батьків")
async def parent_link_start(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return
    students = await _get_all_active_students(session)
    if not students:
        await message.answer("Немає активних учнів.", reply_markup=admin_other_keyboard())
        return
    kb = parent_link_keyboard(students)
    await state.set_state(ParentLinkStates.waiting_student)
    await message.answer(
        "Обери учня, для якого згенерувати посилання для батьків:",
        reply_markup=kb,
    )


@router.callback_query(F.data.startswith("parent_link:"))
async def parent_link_callback(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await callback.answer("Недостатньо прав.", show_alert=True)
        return
    try:
        _, user_id_str = callback.data.split(":", 1)
        user_id = int(user_id_str)
    except (ValueError, AttributeError):
        await callback.answer("Некоректні дані.", show_alert=True)
        return
    user = await session.get(User, user_id)
    if not user:
        await callback.answer("Учня не знайдено.", show_alert=True)
        return
    pt = await create_parent_token(session, user.id, expires_days=90)
    cfg = get_config()
    bot_me = await callback.bot.get_me()
    link = f"https://t.me/{bot_me.username}?start=parent_{pt.token}"
    await callback.message.answer(
        f"Посилання для батьків учня <b>{user.last_name} {user.first_name}</b> (дійсне 90 днів):\n"
        f"<code>{link}</code>\n\nНадішли його батькам — вони зможуть переглядати рейтинг та баланс без реєстрації в боті.",
        reply_markup=admin_other_keyboard(),
    )
    await state.clear()
    await callback.answer()


@router.message(F.text == "Розсилка повідомлень")
async def broadcast_start_button(
    message: Message,
    state: FSMContext,
    role: str,
) -> None:
    await broadcast_start(message, state, role)


@router.callback_query(F.data == "stats:month")
async def stats_month_callback(
    callback: CallbackQuery,
    session: AsyncSession,
    role: str,
) -> None:
    """Показати повний рейтинг за поточний місяць."""
    if not _ensure_admin(role):
        await callback.answer("Недостатньо прав для цієї дії.", show_alert=True)
        return

    now = datetime.utcnow()
    month_label = now.strftime("%Y-%m")

    rows = list(await get_ratings_monthly(session, month_label))
    if not rows:
        await callback.answer("Ще немає даних за цей місяць.", show_alert=True)
        return

    lines: list[str] = [f"📅 Статистика за місяць {month_label}:", ""]
    for idx, (u, points) in enumerate(rows, start=1):
        lines.append(f"{idx}. {u.last_name} {u.first_name} — {float(points or 0.0):.1f} очок")

    if callback.message:
        await callback.message.answer("\n".join(lines))
    await callback.answer()


@router.callback_query(F.data == "stats:semester")
async def stats_semester_callback(
    callback: CallbackQuery,
    session: AsyncSession,
    role: str,
) -> None:
    """Показати повний рейтинг за поточний семестр."""
    if not _ensure_admin(role):
        await callback.answer("Недостатньо прав для цієї дії.", show_alert=True)
        return

    now = datetime.utcnow()
    semester = "S1" if now.month <= 6 else "S2"
    semester_label = f"{now.year}-{semester}"

    rows = list(await get_ratings_semester(session, semester_label))
    if not rows:
        await callback.answer("Ще немає даних за цей семестр.", show_alert=True)
        return

    lines: list[str] = [f"📘 Статистика за семестр {semester_label}:", ""]
    for idx, (u, points) in enumerate(rows, start=1):
        lines.append(f"{idx}. {u.last_name} {u.first_name} — {float(points or 0.0):.1f} очок")

    if callback.message:
        await callback.message.answer("\n".join(lines))
    await callback.answer()


@router.callback_query(F.data.startswith("stats_reset:"))
async def stats_reset_start(
    callback: CallbackQuery,
    role: str,
) -> None:
    """Почати процес обнулення статистики (очок) учнів."""
    if not _ensure_admin(role):
        await callback.answer("Недостатньо прав для цієї дії.", show_alert=True)
        return

    # Витягуємо тип: month / semester
    scope = "all"
    try:
        _, scope = callback.data.split(":", 1)
    except ValueError:
        scope = "all"

    if scope == "month":
        scope_text = "за місяць"
    elif scope == "semester":
        scope_text = "за семестр"
    else:
        scope_text = ""

    if callback.message:
        await callback.message.answer(
            "Ти збираєшся анулювати статистику (очки) всіх учнів "
            f"{scope_text if scope_text else ''}.\n"
            "Це вплине на поточний рейтинг.\n\n"
            "Підтвердити дію?",
            reply_markup=stats_reset_confirm_keyboard(scope),
        )
    await callback.answer()


@router.callback_query(F.data.startswith("stats_reset_cancel:"))
async def stats_reset_cancel(
    callback: CallbackQuery,
    role: str,
) -> None:
    """Скасувати обнулення статистики."""
    if not _ensure_admin(role):
        await callback.answer("Недостатньо прав для цієї дії.", show_alert=True)
        return

    await callback.answer("Анулювання статистики скасовано.", show_alert=True)


@router.callback_query(F.data.startswith("stats_reset_confirm:"))
async def stats_reset_confirm(
    callback: CallbackQuery,
    session: AsyncSession,
    role: str,
) -> None:
    """Підтвердити і виконати обнулення статистики (очок) всіх учнів."""
    if not _ensure_admin(role):
        await callback.answer("Недостатньо прав для цієї дії.", show_alert=True)
        return

    # Визначаємо, що саме анулюємо (поки що логіка однакова, відрізняється текст)
    scope = "all"
    try:
        _, scope = callback.data.split(":", 1)
    except ValueError:
        scope = "all"

    # Обнуляємо очки всіх учнів (роль student)
    stmt: Select[tuple[User]] = select(User).where(User.role == "student")
    result = await session.execute(stmt)
    users = list(result.scalars().all())

    for u in users:
        u.points = 0.0

    await session.commit()

    # Лог у службовий чат
    cfg = get_config()
    admin_user = await get_user_by_telegram_id(session, callback.from_user.id)
    admin_name = f"{admin_user.last_name} {admin_user.first_name}" if admin_user else "Адмін"

    log_text = (
        "♻️ <b>Анулювання статистики</b>\n"
        f"Виконавець: <b>{admin_name}</b> (tg id: <code>{callback.from_user.id}</code>)\n"
        "Усім учням (роль student) скинуто очки до 0.0.\n"
        f"Тип анулювання: {scope}."
    )
    try:
        await callback.bot.send_message(chat_id=cfg.log_chat_id, text=log_text)
    except Exception:
        pass

    if callback.message:
        await callback.message.answer("Статистику (очки) всіх учнів анульовано.")

    await callback.answer("Статистику анульовано.", show_alert=True)


@router.message(FundAdjustStates.waiting_confirm)
async def class_fund_adjust_confirm(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    """Підтвердження або скасування зміни балансу копілки класу."""
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        await state.clear()
        return

    text = (message.text or "").strip().lower()
    data = await state.get_data()
    amount = float(data.get("amount") or 0.0)
    description = str(data.get("description") or "")

    if text not in {"так", "yes", "y"}:
        await state.clear()
        await message.answer("Зміну балансу копілки скасовано.")
        return

    fund = await get_or_create_class_fund(session)
    fund.balance = (fund.balance or 0.0) + amount
    fund.updated_at = datetime.utcnow()
    await session.commit()

    cfg = get_config()
    sign = "+" if amount > 0 else ""
    tag = "#Копілка_поповнення" if amount > 0 else "#Копілка_списання"

    log_text = (
        f"{tag}\n"
        f"Сума: <b>{sign}{amount:.2f}</b>\n"
        f"Новий баланс: <b>{fund.balance:.2f}</b>\n"
    )
    if description:
        log_text += f"Опис: {description}"

    try:
        await message.bot.send_message(chat_id=cfg.log_chat_id, text=log_text)
    except Exception:
        pass

    await state.clear()
    await message.answer(
        f"Готово. Баланс копілки змінено на {sign}{amount:.2f}.\n"
        f"Поточний баланс: <b>{fund.balance:.2f}</b>."
    )


@router.callback_query(F.data.startswith("shop_edit:"))
async def shop_edit_callback(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await callback.answer("Недостатньо прав для цієї дії.", show_alert=True)
        return

    try:
        _, item_id_str = callback.data.split(":", 1)
        item_id = int(item_id_str)
    except (ValueError, AttributeError):
        await callback.answer("Некоректні дані товару.", show_alert=True)
        return

    item = await session.get(ShopItem, item_id)
    if not item:
        await callback.answer("Товар не знайдено.", show_alert=True)
        return

    await state.set_state(AdminShopEditStates.waiting_name)
    await state.update_data(
        edit_item_id=item.id,
        name=item.name,
        description=item.description,
        price=item.price,
        quantity=item.quantity,
        item_type=item.item_type,
    )

    if callback.message:
        await callback.message.answer(
            f"Редагування товару <b>{item.name}</b>.\n"
            "Введи нову назву або '-' щоб залишити без змін:"
        )

    await callback.answer()


@router.message(AdminShopEditStates.waiting_name)
async def edit_item_name(
    message: Message,
    state: FSMContext,
) -> None:
    text = (message.text or "").strip()
    data = await state.get_data()
    name = data.get("name")
    if text != "-":
        if not text:
            await message.answer("Назва не може бути порожньою. Спробуй ще раз.")
            return
        name = text

    await state.update_data(name=name)
    await state.set_state(AdminShopEditStates.waiting_description)
    await message.answer("Введи новий опис або '-' щоб залишити без змін:")


@router.message(AdminShopEditStates.waiting_description)
async def edit_item_description(
    message: Message,
    state: FSMContext,
) -> None:
    text = (message.text or "").strip()
    data = await state.get_data()
    description = data.get("description") or ""
    if text != "-":
        description = text

    await state.update_data(description=description)
    await state.set_state(AdminShopEditStates.waiting_price)
    await message.answer(
        "Введи нову ціну або '-' щоб залишити без змін (поточна у золоті):"
    )


@router.message(AdminShopEditStates.waiting_price)
async def edit_item_price(
    message: Message,
    state: FSMContext,
) -> None:
    text = (message.text or "").replace(",", ".").strip()
    data = await state.get_data()
    price = float(data.get("price") or 0.0)

    if text != "-":
        try:
            new_price = float(text)
        except ValueError:
            await message.answer("Ціна має бути числом. Спробуй ще раз.")
            return

        if new_price <= 0:
            await message.answer("Ціна має бути більшою за нуль.")
            return

        price = new_price

    await state.update_data(price=price)
    await state.set_state(AdminShopEditStates.waiting_quantity)
    await message.answer(
        "Введи нову кількість (ціле число, 0 — безліміт) або '-' щоб залишити без змін:"
    )


@router.message(AdminShopEditStates.waiting_quantity)
async def edit_item_quantity(
    message: Message,
    state: FSMContext,
) -> None:
    text = (message.text or "").strip()
    data = await state.get_data()
    quantity = data.get("quantity")

    if text != "-":
        try:
            qty_val = int(text)
        except ValueError:
            await message.answer("Кількість має бути цілим числом. Спробуй ще раз.")
            return

        if qty_val <= 0:
            quantity = None
        else:
            quantity = qty_val

    await state.update_data(quantity=quantity)
    await state.set_state(AdminShopEditStates.waiting_type)
    await message.answer(
        "Введи новий тип (<code>personal</code>/<code>class</code>) або '-' щоб залишити без змін:"
    )


@router.message(AdminShopEditStates.waiting_type)
async def edit_item_type(
    message: Message,
    state: FSMContext,
) -> None:
    text = (message.text or "").strip().lower()
    data = await state.get_data()
    item_type = data.get("item_type") or "personal"

    if text != "-":
        if text not in {"personal", "class"}:
            await message.answer(
                "Тип має бути або <code>personal</code>, або <code>class</code>, або '-' щоб не змінювати."
            )
            return
        item_type = text

    await state.update_data(item_type=item_type)

    data = await state.get_data()
    name = data.get("name")
    description = data.get("description") or ""
    price = float(data.get("price") or 0.0)
    quantity = data.get("quantity")
    qty_text = "безліміт" if quantity is None else str(quantity)

    await state.set_state(AdminShopEditStates.waiting_confirm)
    await message.answer(
        "Підтвердь зміну товару:\n"
        f"Назва: <b>{name}</b>\n"
        f"Опис: {description}\n"
        f"Ціна: <b>{price:.2f}</b> золота\n"
        f"Кількість: <b>{qty_text}</b>\n"
        f"Тип: <b>{item_type}</b>\n\n"
        "Якщо все вірно — напиши <b>так</b>. Будь-який інший текст — скасування."
    )


@router.message(AdminShopEditStates.waiting_confirm)
async def edit_item_confirm(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        await state.clear()
        return

    text = (message.text or "").strip().lower()
    if text not in {"так", "yes", "y"}:
        await message.answer("Зміни скасовано.")
        await state.clear()
        return

    data = await state.get_data()
    item_id = data.get("edit_item_id")
    item = await session.get(ShopItem, item_id)
    if not item:
        await message.answer("Товар не знайдено.")
        await state.clear()
        return

    item.name = data.get("name")
    item.description = data.get("description") or ""
    item.price = float(data.get("price") or 0.0)
    item.quantity = data.get("quantity")
    item.item_type = data.get("item_type") or "personal"

    await session.commit()

    await message.answer(
        f"Товар <b>{item.name}</b> оновлено.",
        reply_markup=admin_menu_keyboard(),
    )
    await state.clear()


@router.callback_query(F.data.startswith("approve_purchase:"))
async def approve_purchase_callback(
    callback: CallbackQuery,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await callback.answer("Недостатньо прав для цієї дії.", show_alert=True)
        return

    try:
        _, purchase_id_str = callback.data.split(":", 1)
        purchase_id = int(purchase_id_str)
    except (ValueError, AttributeError):
        await callback.answer("Некоректні дані покупку.", show_alert=True)
        return

    purchase = await session.get(Purchase, purchase_id)
    if not purchase:
        await callback.answer("Покупку не знайдено.", show_alert=True)
        return

    if purchase.status == "approved":
        await callback.answer("Цю покупку вже підтверджено.", show_alert=True)
        return
    if purchase.status == "rejected":
        await callback.answer("Цю покупку вже відхилено.", show_alert=True)
        return

    user = await session.get(User, purchase.user_id)
    item = await session.get(ShopItem, purchase.item_id)
    if not user or not item:
        await callback.answer("Дані покупця або товару відсутні.", show_alert=True)
        return

    # Перевірка залишків (на випадок гонок)
    if item.quantity is not None:
        reserved_stmt = select(func.count(Purchase.id)).where(
            Purchase.item_id == item.id,
            Purchase.status.in_(("pending", "approved")),
        )
        reserved_res = await session.execute(reserved_stmt)
        reserved = int(reserved_res.scalar_one() or 0)
        if reserved > item.quantity:
            purchase.status = "rejected"
            await session.commit()
            await callback.answer(
                "Немає залишків. Покупку відхилено.", show_alert=True
            )
            return

    admin_user = await get_user_by_telegram_id(session, callback.from_user.id)

    # personal -> списуємо з user.gold, class -> списуємо з копілки класу
    if item.item_type == "personal":
        # Перевіряємо баланс ще раз
        if (user.gold or 0.0) < item.price:
            purchase.status = "rejected"
            await session.commit()

            try:
                await callback.bot.send_message(
                    chat_id=user.telegram_id,
                    text=(
                        "❌ Твою покупку було відхилено через недостатній баланс золота."
                    ),
                )
            except Exception:
                pass

            if callback.message:
                await callback.message.edit_reply_markup(reply_markup=None)
                await callback.message.edit_text(
                    callback.message.html_text
                    + "\n\n❌ Відхилено (недостатньо золота в учня)."
                )

            await callback.answer("Недостатньо золота в учня. Покупку відхилено.")
            return

        await add_transaction(
            session=session,
            user=user,
            gold_change=-item.price,
            points_change=0.0,
            type="purchase",
            description=f"Покупка: {item.name}",
            confirmed_by=admin_user,
            update_balance=True,
        )
    else:
        fund = await get_or_create_class_fund(session)
        if (fund.balance or 0.0) < item.price:
            purchase.status = "rejected"
            await session.commit()
            try:
                await callback.bot.send_message(
                    chat_id=user.telegram_id,
                    text=(
                        "❌ Твою покупку було відхилено: у копілці класу недостатньо золота."
                    ),
                )
            except Exception:
                pass
            await callback.answer("Недостатньо золота в копілці. Покупку відхилено.")
            return

        fund.balance = (fund.balance or 0.0) - item.price
        fund.updated_at = datetime.utcnow()

    purchase.status = "approved"
    await session.commit()

    # Повідомляємо учня
    try:
        if item.item_type == "personal":
            text = (
                f"✅ Твою покупку товару <b>{item.name}</b> підтверджено.\n"
                f"З твого балансу списано <b>{item.price:.2f}</b> золота."
            )
        else:
            text = (
                f"✅ Твою покупку товару <b>{item.name}</b> підтверджено.\n"
                f"З копілки класу списано <b>{item.price:.2f}</b> золота."
            )
        await callback.bot.send_message(chat_id=user.telegram_id, text=text)
    except Exception:
        pass

    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.message.edit_text(
            callback.message.html_text + "\n\n✅ Покупку підтверджено."
        )

    await callback.answer("Покупку підтверджено.")


@router.callback_query(F.data.startswith("reject_purchase:"))
async def reject_purchase_callback(
    callback: CallbackQuery,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await callback.answer("Недостатньо прав для цієї дії.", show_alert=True)
        return

    try:
        _, purchase_id_str = callback.data.split(":", 1)
        purchase_id = int(purchase_id_str)
    except (ValueError, AttributeError):
        await callback.answer("Некоректні дані покупку.", show_alert=True)
        return

    purchase = await session.get(Purchase, purchase_id)
    if not purchase:
        await callback.answer("Покупку не знайдено.", show_alert=True)
        return

    if purchase.status == "approved":
        await callback.answer("Цю покупку вже підтверджено.", show_alert=True)
        return
    if purchase.status == "rejected":
        await callback.answer("Цю покупку вже відхилено.", show_alert=True)
        return

    user = await session.get(User, purchase.user_id)
    item = await session.get(ShopItem, purchase.item_id)

    purchase.status = "rejected"
    await session.commit()

    # Повідомляємо учня
    if user and item:
        try:
            await callback.bot.send_message(
                chat_id=user.telegram_id,
                text=(
                    f"❌ Твою покупку товару <b>{item.name}</b> було відхилено.\n"
                    "Якщо ти вважаєш, що це помилка — звернися до вчителя."
                ),
            )
        except Exception:
            pass

    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.message.edit_text(
            callback.message.html_text + "\n\n❌ Покупку відхилено."
        )

    await callback.answer("Покупку відхилено.")


@router.message(Command("broadcast"))
async def broadcast_start(
    message: Message,
    state: FSMContext,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    await state.set_state(BroadcastStates.waiting_type)
    await message.answer(
        "Оберіть тип розсилки (напишіть цифру):\n"
        "1 — Повідомлення всім учням\n"
        "2 — Домашнє завдання\n"
        "3 — Опитування"
    )


@router.message(BroadcastStates.waiting_type)
async def broadcast_choose_type(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
) -> None:
    choice = (message.text or "").strip()
    if choice not in {"1", "2", "3"}:
        await message.answer("Введи 1, 2 або 3.")
        return

    if choice == "1":
        await state.set_state(BroadcastStates.waiting_message_text)
        await message.answer("Введи текст повідомлення для всіх учнів:")
    elif choice == "2":
        await state.set_state(BroadcastStates.waiting_hw_subject)

        subjects = await get_all_subjects(session)
        subject_items = [(s.id, s.name) for s in subjects]
        if not subject_items:
            await state.clear()
            await message.answer(
                "Поки що немає жодного предмету.\n"
                "Спочатку додай предмети в адмін-панелі (кнопка «📚 Предмети»)."
            )
            return

        await message.answer(
            "Обери предмет для домашнього завдання:",
            reply_markup=subjects_keyboard(subject_items),
        )
    else:
        await state.set_state(BroadcastStates.waiting_poll_question)
        await message.answer("Введи питання для опитування:")


@router.message(BroadcastStates.waiting_message_text)
async def broadcast_message_text(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        await state.clear()
        return

    text = (message.text or "").strip()
    if not text:
        await message.answer("Текст не може бути порожнім.")
        return

    students = await _get_all_active_students(session)
    sent = 0
    for u in students:
        try:
            await message.bot.send_message(
                chat_id=u.telegram_id,
                text=text,
            )
            sent += 1
        except Exception:
            continue

    await state.clear()
    await message.answer(f"Розсилку надіслано {sent} учням.")


@router.callback_query(
    BroadcastStates.waiting_hw_subject,
    F.data.startswith("subject:"),
)
async def broadcast_hw_subject_callback(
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
    await state.set_state(BroadcastStates.waiting_hw_text)

    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.message.answer(
            f"Введи текст домашнього завдання з предмету <b>{subject_name}</b>:"
        )

    await callback.answer()


@router.message(BroadcastStates.waiting_hw_text)
async def broadcast_hw_text(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        await state.clear()
        return

    data = await state.get_data()
    subject = data.get("subject")
    if not subject:
        await message.answer("Не вдалося визначити предмет. Спробуй ще раз /broadcast.")
        await state.clear()
        return

    hw_text = (message.text or "").strip()
    if not hw_text:
        await message.answer("Текст домашнього завдання не може бути порожнім.")
        return

    students = await _get_all_active_students(session)
    sent = 0
    body = f"📚 <b>Домашнє завдання з {subject}</b>:\n{hw_text}"
    for u in students:
        try:
            await message.bot.send_message(chat_id=u.telegram_id, text=body)
            sent += 1
        except Exception:
            continue

    await state.clear()
    await message.answer(f"Домашнє завдання надіслано {sent} учням.")


_poll_storage: dict[int, dict] = {}
_poll_counter: int = 0


@router.message(BroadcastStates.waiting_poll_question)
async def broadcast_poll_question(
    message: Message,
    state: FSMContext,
) -> None:
    question = (message.text or "").strip()
    if not question:
        await message.answer("Питання не може бути порожнім.")
        return

    await state.update_data(question=question)
    await state.set_state(BroadcastStates.waiting_poll_options)
    await message.answer(
        "Введи варіанти відповідей через кому.\n"
        "Наприклад: Так, Ні, Не знаю"
    )


@router.message(BroadcastStates.waiting_poll_options)
async def broadcast_poll_options(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        await state.clear()
        return

    text = (message.text or "").strip()
    options = [opt.strip() for opt in text.split(",") if opt.strip()]
    if len(options) < 2:
        await message.answer("Потрібно щонайменше два варіанти відповіді.")
        return

    data = await state.get_data()
    question = data.get("question")
    if not question:
        await message.answer("Не вдалося зберегти питання. Спробуй ще раз /broadcast.")
        await state.clear()
        return

    global _poll_counter
    _poll_counter += 1
    poll_id = _poll_counter

    _poll_storage[poll_id] = {
        "question": question,
        "options": options,
        "votes": {},  # telegram_id -> index
    }

    # Формуємо inline-кнопки опитування
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=opt,
                    callback_data=f"poll:{poll_id}:{idx}",
                )
            ]
            for idx, opt in enumerate(options)
        ]
    )

    students = await _get_all_active_students(session)
    sent = 0
    body = f"📊 <b>Опитування</b>\n{question}"
    for u in students:
        try:
            await message.bot.send_message(
                chat_id=u.telegram_id, text=body, reply_markup=keyboard
            )
            sent += 1
        except Exception:
            continue

    cfg = get_config()

    # Початкове повідомлення з результатами в службовий чат
    results_text = _render_poll_results(poll_id)
    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

    refresh_keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🔄 Оновити результати",
                    callback_data=f"poll_refresh:{poll_id}",
                )
            ]
        ]
    )

    await message.bot.send_message(
        chat_id=cfg.log_chat_id,
        text=results_text,
        reply_markup=refresh_keyboard,
    )

    await state.clear()
    await message.answer("Опитування надіслано.")


def _render_poll_results(poll_id: int) -> str:
    poll = _poll_storage.get(poll_id)
    if not poll:
        return "Це опитування більше не активне."

    options = poll["options"]
    votes: dict[int, int] = poll["votes"]

    counts = [0] * len(options)
    for idx in votes.values():
        if 0 <= idx < len(counts):
            counts[idx] += 1

    total = sum(counts)
    lines: list[str] = [f"📊 <b>Результати опитування ID {poll_id}</b>"]
    lines.append(poll["question"])
    lines.append("")
    for idx, opt in enumerate(options):
        c = counts[idx]
        percent = (c / total * 100) if total > 0 else 0
        lines.append(f"{opt}: {c} голос(ів) ({percent:.1f}%)")

    return "\n".join(lines)


@router.message(F.text == "📚 Предмети")
async def manage_subjects(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    """Адмін-меню для керування списком предметів."""
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    subjects = await get_all_subjects(session)
    lines: list[str] = []
    if subjects:
        lines.append("Поточні предмети:")
        for subj in subjects:
            lines.append(f"{subj.id}. {subj.name}")
    else:
        lines.append("Поки що немає жодного предмету.")

    await state.set_state(SubjectManageStates.waiting_action)
    await message.answer(
        "\n".join(lines) + "\n\nОберіть дію нижче:",
        reply_markup=subject_manage_keyboard(),
    )


@router.message(SubjectManageStates.waiting_action)
async def subjects_manage_action(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        await state.clear()
        return

    text = (message.text or "").strip()
    if text in {"⬅️ Назад до адмін-меню", "⬅️ Назад до меню"}:
        await state.clear()
        await message.answer("Повернуто до адмін-меню.", reply_markup=admin_menu_keyboard())
        return

    if text in {"➕ Додати предмет", "add", "/add_subject"}:
        await state.set_state(SubjectManageStates.waiting_add_name)
        await message.answer(
            "Введи назву предмета для додавання:",
            reply_markup=cancel_keyboard(),
        )
        return

    if text in {"🗑 Видалити предмет", "del"}:
        await state.set_state(SubjectManageStates.waiting_delete_id)
        await message.answer(
            "Введи ID предмета для видалення, наприклад: <code>3</code>",
            reply_markup=cancel_keyboard(),
        )
        return

    if text.lower().startswith("add "):
        name = text[4:].strip()
        if not name:
            await message.answer("Формат: <code>add &lt;назва&gt;</code>")
            return
        created = await create_subject(session, name)
        if created is None:
            await message.answer("Назва предмету не може бути порожньою.")
            return
        subjects = await get_all_subjects(session)
        listing = "\n".join(f"{s.id}. {s.name}" for s in subjects)
        await message.answer(
            f"Предмет <b>{created.name}</b> збережено.\n\nПоточний список предметів:\n{listing}",
            reply_markup=subject_manage_keyboard(),
        )
        await state.set_state(SubjectManageStates.waiting_action)
        return

    if text.lower().startswith("del "):
        parts = text.split(maxsplit=1)
        if len(parts) != 2 or not parts[1].isdigit():
            await message.answer("Формат видалення: <code>del ID</code>")
            return
        subject_id = int(parts[1])
        ok = await delete_subject_by_id(session, subject_id)
        if not ok:
            await message.answer("Предмет з таким ID не знайдено.")
            return
        subjects = await get_all_subjects(session)
        if subjects:
            listing = "\n".join(f"{s.id}. {s.name}" for s in subjects)
            await message.answer(
                "Предмет видалено.\n\nОновлений список предметів:\n" + listing,
                reply_markup=subject_manage_keyboard(),
            )
        else:
            await message.answer("Предмет видалено. Тепер список предметів порожній.", reply_markup=subject_manage_keyboard())
        await state.set_state(SubjectManageStates.waiting_action)
        return

    await message.answer(
        "Оберіть дію кнопками або введіть <code>add &lt;назва&gt;</code> / <code>del &lt;ID&gt;</code>.",
        reply_markup=subject_manage_keyboard(),
    )


@router.message(SubjectManageStates.waiting_add_name)
async def subject_add_name(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        await state.clear()
        return

    text = (message.text or "").strip()
    if text in {"❌ Скасувати", "/cancel"}:
        await state.clear()
        await message.answer("Додавання предмета скасовано.", reply_markup=admin_menu_keyboard())
        return

    if not text:
        await message.answer("Назва предмета не може бути порожньою. Спробуй ще раз.")
        return

    created = await create_subject(session, text)
    if created is None:
        await message.answer("Назва предмету не може бути порожньою.")
        return

    subjects = await get_all_subjects(session)
    listing = "\n".join(f"{s.id}. {s.name}" for s in subjects)
    await message.answer(
        f"Предмет <b>{created.name}</b> збережено.\n\nПоточний список предметів:\n{listing}",
        reply_markup=subject_manage_keyboard(),
    )
    await state.set_state(SubjectManageStates.waiting_action)


@router.message(SubjectManageStates.waiting_delete_id)
async def subject_delete_id(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        await state.clear()
        return

    text = (message.text or "").strip()
    if text in {"❌ Скасувати", "/cancel"}:
        await state.clear()
        await message.answer("Видалення предмета скасовано.", reply_markup=admin_menu_keyboard())
        return

    if not text.isdigit():
        await message.answer("ID має бути числом. Наприклад: <code>3</code>")
        return

    subject_id = int(text)
    ok = await delete_subject_by_id(session, subject_id)
    if not ok:
        await message.answer("Предмет з таким ID не знайдено.")
        return

    subjects = await get_all_subjects(session)
    if subjects:
        listing = "\n".join(f"{s.id}. {s.name}" for s in subjects)
        await message.answer(
            "Предмет видалено.\n\nОновлений список предметів:\n" + listing,
            reply_markup=subject_manage_keyboard(),
        )
    else:
        await message.answer("Предмет видалено. Тепер список предметів порожній.", reply_markup=subject_manage_keyboard())
    await state.set_state(SubjectManageStates.waiting_action)


@router.message(F.text == "👥 Учні")
@router.message(Command("users"))
async def list_users(
    message: Message,
    session: AsyncSession,
    role: str,
) -> None:
    """Список учнів з можливістю видалення (тільки для адміна)."""
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    stmt: Select[tuple[User]] = select(User).where(
        User.role != "guest",
        User.status != "blocked",
    ).order_by(User.last_name, User.first_name)
    result = await session.execute(stmt)
    users = list(result.scalars().all())

    if not users:
        await message.answer("У базі поки немає учнів.")
        return

    # Підрахунок просто по Python-обʼєктах, щоб не ускладнювати SQL
    total_students = sum(1 for u in users if u.role == "student")
    total_gold = sum(float(u.gold or 0.0) for u in users)
    total_points = sum(float(u.points or 0.0) for u in users)
    avg_points = total_points / total_students if total_students > 0 else 0.0

    lines: list[str] = ["Список учнів (ID | tg | ПІБ | роль,статус | 💰 | ⭐):"]
    for u in users:
        lines.append(
            f"{u.id} | {u.telegram_id} | {u.last_name} {u.first_name} | "
            f"{u.role},{u.status} | {(u.gold or 0.0):.1f} | {(u.points or 0.0):.1f}"
        )

    lines.append("")
    lines.append(
        f"Активних учнів (без гостей): <b>{total_students}</b>."
    )
    lines.append(
        f"Середній баланс очок серед учнів: <b>{avg_points:.1f}</b>."
    )
    lines.append(
        "Щоб деактивувати учня, використай команду: "
        "<code>/del_user</code> (наприклад: <code>/del_user 3</code>)."
    )

    await message.answer("\n".join(lines))


@router.message(Command("del_user"))
async def delete_user_cmd(
    message: Message,
    session: AsyncSession,
    role: str,
) -> None:
    """Видалити учня за ID (тільки для адміна)."""
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    parts = (message.text or "").split(maxsplit=1)
    if len(parts) != 2 or not parts[1].isdigit():
        await message.answer(
            "Формат: <code>/del_user &lt;ID&gt;</code>, наприклад: <code>/del_user 3</code>."
        )
        return

    user_id = int(parts[1])
    user = await session.get(User, user_id)
    if not user:
        await message.answer("Учня з таким ID не знайдено.")
        return

    # Мʼяке видалення: блокуємо учня, щоб уникнути проблем з повʼязаними даними
    user.status = "blocked"
    await session.commit()

    text = f"Учня <b>{user.last_name} {user.first_name}</b> (ID {user.id}) деактивовано."
    await message.answer(text)

    # Повідомлення у лог-чат
    cfg = get_config()
    if cfg.log_chat_id:
        try:
            admin_name = (
                message.from_user.full_name
                if message.from_user and message.from_user.full_name
                else f"tg id: {message.from_user.id}"
            )
            log_text = (
                "#Учня_деактивовано\n"
                f"Адмін: <b>{admin_name}</b>\n"
                f"Учень: <b>{user.last_name} {user.first_name}</b> "
                f"(ID {user.id}, tg id: {user.telegram_id})"
            )
            await message.bot.send_message(chat_id=cfg.log_chat_id, text=log_text)
        except Exception:
            # Не ламаємо команду, якщо лог-чат недоступний
            pass


@router.message(Command("ban"))
async def ban_user_cmd(
    message: Message,
    session: AsyncSession,
    role: str,
) -> None:
    """Тимчасово забанити учня на вказаний час (за замовчуванням 24 години).

    Формат: /ban <ID> [годин] [причина]
    Приклад: /ban 3 24 Спам у чаті
    """
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    tokens = (message.text or "").split()
    if len(tokens) < 2 or not tokens[1].isdigit():
        await message.answer(
            "Формат: <code>/ban &lt;ID&gt; [годин] [причина]</code>\n"
            "Наприклад: <code>/ban 3 24 Спам у чаті</code>."
        )
        return

    user_id = int(tokens[1])
    hours: int = 24
    reason = ""

    if len(tokens) >= 3:
        try:
            hours = int(tokens[2])
            reason = " ".join(tokens[3:]) if len(tokens) > 3 else ""
        except ValueError:
            hours = 24
            reason = " ".join(tokens[2:])

    user = await session.get(User, user_id)
    if not user:
        await message.answer("Учня з таким ID не знайдено.")
        return

    ban = await create_temp_ban(session, user, hours, reason or None)

    until_text = ban.until.strftime("%Y-%m-%d %H:%M")
    await message.answer(
        f"Учня <b>{user.last_name} {user.first_name}</b> (ID {user.id}) заблоковано "
        f"до <b>{until_text}</b>.\n"
        "Він не зможе користуватись меню учня до закінчення бану."
    )

    # Пробуємо повідомити учня
    try:
        text = (
            "⛔️ Ти тимчасово заблокований у КласБот.\n"
            f"Бан діє до: <b>{until_text}</b>."
        )
        if reason:
            text += f"\nПричина: {reason}"
        await message.bot.send_message(chat_id=user.telegram_id, text=text)
    except Exception:
        pass


@router.message(Command("add_subject"))
async def add_subject_cmd(
    message: Message,
    session: AsyncSession,
    role: str,
) -> None:
    """Додати предмет через явну команду /add_subject <назва>."""
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    text = (message.text or "").strip()
    if not text:
        await message.answer(
            "Формат: <code>/add_subject &lt;Назва предмета&gt;</code>, наприклад: <code>/add_subject Математика</code>."
        )
        return

    parts = text.split(maxsplit=1)
    if len(parts) != 2:
        await message.answer(
            "Формат: <code>/add_subject &lt;Назва предмета&gt;</code>, наприклад: <code>/add_subject Математика</code>."
        )
        return

    created = await create_subject(session, parts[1])
    if created is None:
        await message.answer("Назва предмету не може бути порожньою.")
        return

    subjects = await get_all_subjects(session)
    listing = "\n".join(f"{s.id}. {s.name}" for s in subjects)
    await message.answer(
        f"Предмет <b>{created.name}</b> збережено.\n\nПоточний список предметів:\n{listing}"
    )


@router.message(Command("unban"))
async def unban_user_cmd(
    message: Message,
    session: AsyncSession,
    role: str,
) -> None:
    """Достроково зняти тимчасовий бан з учня (тільки для адміна).

    Формат: /unban <ID>
    Приклад: /unban 3
    """
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    tokens = (message.text or "").split()
    if len(tokens) != 2 or not tokens[1].isdigit():
        await message.answer(
            "Формат: <code>/unban &lt;ID&gt;</code>, наприклад: <code>/unban 3</code>."
        )
        return

    user_id = int(tokens[1])
    user = await session.get(User, user_id)
    if not user:
        await message.answer("Учня з таким ID не знайдено.")
        return

    # Перевіряємо, чи є активний бан
    active_ban = await get_active_ban_for_user(session, user)
    if not active_ban:
        await message.answer(
            f"У учня <b>{user.last_name} {user.first_name}</b> зараз немає активного бану."
        )
        return

    # Знімаємо бан: робимо так, щоб він вже закінчився
    active_ban.until = datetime.utcnow()
    await session.commit()

    until_text = active_ban.until.strftime("%Y-%m-%d %H:%M")
    await message.answer(
        f"Бан для учня <b>{user.last_name} {user.first_name}</b> (ID {user.id}) "
        f"було достроково знято (новий час завершення: <b>{until_text}</b>)."
    )

    # Пробуємо повідомити учня
    try:
        await message.bot.send_message(
            chat_id=user.telegram_id,
            text=(
                "✅ Твій бан у КласБот достроково знято.\n"
                "Ти знову можеш користуватись меню учня."
            ),
        )
    except Exception:
        pass

@router.message(SubjectManageStates.waiting_command)
async def subjects_manage_command(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        await state.clear()
        return

    text = (message.text or "").strip()
    if text in {"❌ Скасувати", "/cancel"}:
        await state.clear()
        await message.answer("Операцію скасовано.", reply_markup=admin_menu_keyboard())
        return

    if not text:
        await message.answer(
            "Невірний формат. Використовуйте <code>add &lt;назва&gt;</code> або <code>del &lt;ID&gt;</code>."
        )
        return

    if text.lower().startswith("del "):
        parts = text.split(maxsplit=1)
        if len(parts) != 2 or not parts[1].isdigit():
            await message.answer(
                "Формат видалення: <code>del ID</code>, наприклад: <code>del 3</code>."
            )
            return

        subject_id = int(parts[1])
        ok = await delete_subject_by_id(session, subject_id)
        if not ok:
            await message.answer("Предмет з таким ID не знайдено.")
            return

        subjects = await get_all_subjects(session)
        if subjects:
            listing = "\n".join(f"{s.id}. {s.name}" for s in subjects)
            await message.answer(
                "Предмет видалено.\n\nОновлений список предметів:\n" + listing,
                reply_markup=subject_manage_keyboard(),
            )
        else:
            await message.answer("Предмет видалено. Тепер список предметів порожній.", reply_markup=subject_manage_keyboard())
        await state.set_state(SubjectManageStates.waiting_action)
        return

    if text.lower().startswith("add "):
        name = text[4:].strip()
        if not name:
            await message.answer(
                "Формат додавання: <code>add &lt;назва&gt;</code>, наприклад: <code>add Математика</code>."
            )
            return

        created = await create_subject(session, name)
        if not created:
            await message.answer("Назва предмету не може бути порожньою.")
            return

        subjects = await get_all_subjects(session)
        listing = "\n".join(f"{s.id}. {s.name}" for s in subjects)
        await message.answer(
            f"Предмет <b>{created.name}</b> збережено.\n\nПоточний список предметів:\n{listing}",
            reply_markup=subject_manage_keyboard(),
        )
        await state.set_state(SubjectManageStates.waiting_action)
        return

    await message.answer(
        "Неправильний формат. Використовуйте <code>add &lt;назва&gt;</code> або <code>del &lt;ID&gt;</code>.",
        reply_markup=subject_manage_keyboard(),
    )


@router.callback_query(F.data.startswith("poll:"))
async def poll_vote_callback(
    callback: CallbackQuery,
) -> None:
    try:
        _, poll_id_str, opt_index_str = callback.data.split(":", 2)
        poll_id = int(poll_id_str)
        opt_index = int(opt_index_str)
    except (ValueError, AttributeError):
        await callback.answer("Некоректні дані опитування.", show_alert=True)
        return

    poll = _poll_storage.get(poll_id)
    if not poll:
        await callback.answer("Це опитування більше не активне.", show_alert=True)
        return

    options = poll["options"]
    if not (0 <= opt_index < len(options)):
        await callback.answer("Некоректний варіант.", show_alert=True)
        return

    voter_id = callback.from_user.id
    if voter_id in poll["votes"]:
        await callback.answer("Ти вже голосував у цьому опитуванні.", show_alert=True)
        return

    poll["votes"][voter_id] = opt_index

    await callback.answer("Відповідь зараховано.")


@router.callback_query(F.data.startswith("poll_refresh:"))
async def poll_refresh_callback(
    callback: CallbackQuery,
) -> None:
    try:
        _, poll_id_str = callback.data.split(":", 1)
        poll_id = int(poll_id_str)
    except (ValueError, AttributeError):
        await callback.answer("Некоректні дані опитування.", show_alert=True)
        return

    poll = _poll_storage.get(poll_id)
    if not poll:
        await callback.answer("Це опитування більше не активне.", show_alert=True)
        if callback.message:
            await callback.message.edit_reply_markup(reply_markup=None)
        return

    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

    text = _render_poll_results(poll_id)
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🔄 Оновити результати",
                    callback_data=f"poll_refresh:{poll_id}",
                )
            ]
        ]
    )

    if callback.message:
        await callback.message.edit_text(text, reply_markup=keyboard)

    await callback.answer("Результати оновлено.")


@router.message(Command("user_history"))
async def user_history(
    message: Message,
    session: AsyncSession,
    role: str,
) -> None:
    """Показати останні транзакції учня за прізвищем або ID (тільки для адміна)."""
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await message.answer(
            "Формат: <code>/user_history &lt;прізвище або ID&gt;</code>\n"
            "Наприклад: <code>/user_history Шевченко</code> або <code>/user_history 12</code>."
        )
        return

    query = parts[1].strip()

    # Якщо передали числовий ID користувача
    user_obj: User | None = None
    if query.isdigit():
        user_obj = await session.get(User, int(query))
        if not user_obj:
            await message.answer("Учня з таким ID не знайдено.")
            return
    else:
        stmt: Select[tuple[User]] = select(User).where(
            or_(
                User.last_name.ilike(f"%{query}%"),
                User.first_name.ilike(f"%{query}%"),
            ),
            User.status == "active",
        )
        result = await session.execute(stmt)
        users = list(result.scalars().all())
        if not users:
            await message.answer("Активних учнів з таким прізвищем не знайдено.")
            return
        if len(users) > 1:
            listing = "\n".join(f"{u.id}. {u.last_name} {u.first_name}" for u in users)
            await message.answer(
                "Знайдено кілька учнів. Вкажи ID учня:\n" + listing
            )
            return
        user_obj = users[0]

    transactions = await get_user_transactions(session, user_obj, limit=20)
    if not transactions:
        await message.answer(
            f"У учня <b>{user_obj.last_name} {user_obj.first_name}</b> поки немає транзакцій."
        )
        return

    lines = [
        f"Останні транзакції для <b>{user_obj.last_name} {user_obj.first_name}</b>:"
    ]
    for tx in transactions:
        sign_g = "+" if tx.gold_change >= 0 else ""
        sign_p = "+" if tx.points_change >= 0 else ""
        lines.append(
            f"- [{tx.created_at.strftime('%Y-%m-%d')}] "
            f"золото: {sign_g}{tx.gold_change:.2f}, "
            f"очки: {sign_p}{tx.points_change:.2f} "
            f"(<code>{tx.type}</code>) — {tx.description}"
        )

    await message.answer("\n".join(lines))


@router.message(Command("reset_progress"))
async def reset_progress_command(
    message: Message,
    role: str,
) -> None:
    """Команда для глобального обнулення золота, очок, історії та статистики."""
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    await message.answer(
        "⚠️ <b>Попередження:</b> ця дія скине <b>все золото</b>, <b>всі очки</b>, <b>історію транзакцій</b>, <b>статистику</b> і <b>баланс копілки</b> для всіх активних учнів.\n\n"
        "Залишаться лише користувачі та товари в крамничці.\n\n"
        "Підтвердити скидання?",
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(text="✅ Підтвердити", callback_data="reset_progress_confirm"),
                    InlineKeyboardButton(text="❌ Скасувати", callback_data="reset_progress_cancel"),
                ]
            ]
        ),
    )


@router.callback_query(F.data == "reset_progress_cancel")
async def reset_progress_cancel(callback: CallbackQuery, role: str) -> None:
    if not _ensure_admin(role):
        await callback.answer("Недостатньо прав.", show_alert=True)
        return
    await callback.answer("Скидання скасовано.", show_alert=True)


@router.callback_query(F.data == "reset_progress_confirm")
async def reset_progress_confirm(callback: CallbackQuery, session: AsyncSession, role: str) -> None:
    if not _ensure_admin(role):
        await callback.answer("Недостатньо прав.", show_alert=True)
        return

    summary = await reset_user_progress_and_history(session)
    cfg = get_config()
    admin_user = await get_user_by_telegram_id(session, callback.from_user.id)
    admin_name = f"{admin_user.last_name} {admin_user.first_name}" if admin_user else "Адмін"
    try:
        await callback.bot.send_message(
            chat_id=cfg.log_chat_id,
            text=(
                "♻️ <b>Глобальне скидання прогресу</b>\n"
                f"Виконавець: <b>{admin_name}</b> (tg id: <code>{callback.from_user.id}</code>)\n"
                "Скинуті: золото, очки, транзакції, статистика, баланс копілки.\n"
                "Залишились: користувачі та товари в магазині."
            ),
        )
    except Exception:
        pass

    if callback.message:
        await callback.message.answer("Глобальне скидання прогресу виконано.")
    await callback.answer("Прогрес успішно скинуто.", show_alert=True)


@router.message(Command("sms"))
async def direct_message_start(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    text = (message.get_command() or "").strip()
    raw = message.text or ""
    query = raw.replace("/sms", "", 1).strip()
    if not query:
        await state.set_state(DirectMessageStates.waiting_target)
        await message.answer(
            "Введи прізвище учня для прямого чату, наприклад: <b>/sms Петренко</b> або просто введи прізвище.",
            reply_markup=cancel_keyboard(),
        )
        return

    matches = await search_students_by_name(session, query, limit=5)
    if not matches:
        await message.answer("Учня з таким прізвищем не знайдено. Спробуй ще раз через /sms або введи прізвище.")
        return

    if len(matches) == 1:
        target = matches[0]
        await state.clear()
        await state.update_data(direct_message_target_id=target.telegram_id, direct_message_target_name=f"{target.first_name} {target.last_name}".strip())
        await state.set_state(DirectMessageStates.waiting_message)
        await message.answer(
            f"Прямий чат відкрито з учнем <b>{target.first_name} {target.last_name}</b>.<br>Пиши повідомлення — воно відразу надійде йому.\n\nДля закриття чату введи /close_sms",
            reply_markup=cancel_keyboard(),
        )
        return

    options = "\n".join(
        f"• <b>{u.first_name} {u.last_name}</b> (tg id: <code>{u.telegram_id}</code>)"
        for u in matches
    )
    await state.set_state(DirectMessageStates.waiting_target)
    await message.answer(
        "Знайдено кілька учнів. Вкажи точне прізвище або ім'я:\n\n" + options,
        reply_markup=cancel_keyboard(),
    )


@router.message(Command("close_sms"))
async def direct_message_close(
    message: Message,
    state: FSMContext,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    current = await state.get_state()
    if current and current.startswith("DirectMessageStates"):
        await state.clear()
        await message.answer("Прямий чат закрито. Далі повідомлення не будуть надсилатися учню.", reply_markup=None)
        return

    await message.answer("Прямий чат не відкритий.", reply_markup=None)


@router.message(DirectMessageStates.waiting_target)
async def direct_message_target(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        return

    text = (message.text or "").strip()
    if text in {"❌ Скасувати", "/cancel", "/close_sms"}:
        await state.clear()
        await message.answer("Прямий чат закрито.", reply_markup=None)
        return

    matches = await search_students_by_name(session, text, limit=5)
    if not matches:
        await message.answer("Учня за таким прізвищем не знайдено. Спробуй ще раз.")
        return

    if len(matches) == 1:
        target = matches[0]
        await state.clear()
        await state.update_data(direct_message_target_id=target.telegram_id, direct_message_target_name=f"{target.first_name} {target.last_name}".strip())
        await state.set_state(DirectMessageStates.waiting_message)
        await message.answer(
            f"Прямий чат відкрито з учнем <b>{target.first_name} {target.last_name}</b>.\nПиши повідомлення — воно надійде йому.\n\nДля закриття чату введи /close_sms",
            reply_markup=cancel_keyboard(),
        )
        return

    options = "\n".join(
        f"• <b>{u.first_name} {u.last_name}</b> (tg id: <code>{u.telegram_id}</code>)"
        for u in matches
    )
    await message.answer("Знайдено кілька учнів. Вкажи точніше:\n\n" + options)


@router.message(DirectMessageStates.waiting_message)
async def direct_message_text(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        return

    text = (message.text or "").strip()
    if text in {"❌ Скасувати", "/cancel", "/close_sms"}:
        await state.clear()
        await message.answer("Прямий чат закрито.", reply_markup=None)
        return

    if not text:
        await message.answer("Повідомлення не може бути пустим.")
        return

    data = await state.get_data()
    target_id = data.get("direct_message_target_id")
    target_name = data.get("direct_message_target_name") or "учень"
    if not target_id:
        await state.clear()
        await message.answer("Не вдалося визначити учня. Відкрий чат знову через /sms.")
        return

    try:
        await message.bot.send_message(
            chat_id=int(target_id),
            text=f"💬 <b>Повідомлення від вчителя</b>\n{text}",
        )
    except Exception as exc:
        await message.answer(f"Не вдалося надіслати повідомлення учню: {exc}")
        return

    await state.clear()
    await message.answer(f"Повідомлення для <b>{target_name}</b> надіслано.", reply_markup=None)


@router.message(FeedbackReplyStates.waiting_message)
async def reply_to_user_message(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        return

    text = (message.text or "").strip()
    if text in {"❌ Скасувати", "/cancel"}:
        await state.clear()
        await message.answer("Відповідь скасовано.", reply_markup=None)
        return
    if not text:
        await message.answer("Відповідь не може бути пустою.")
        return

    data = await state.get_data()
    user_id = data.get("reply_target_user_id")
    if not user_id:
        await message.answer("Не вдалося визначити цільового користувача. Спробуй ще раз через /reply.")
        await state.clear()
        return

    admin_user = await get_user_by_telegram_id(session, message.from_user.id)
    admin_name = f"{admin_user.last_name} {admin_user.first_name}" if admin_user else "Вчитель"
    reply_text = (
        f"💬 <b>Відповідь від вчителя</b>\n"
        f"{text}"
    )

    try:
        await message.bot.send_message(chat_id=int(user_id), text=reply_text)
    except Exception as exc:
        await message.answer(f"Не вдалося надіслати відповідь: {exc}")
        await state.clear()
        return

    complaint_id = data.get("reply_complaint_id")
    if complaint_id:
        complaint = await session.get(Complaint, complaint_id)
        if complaint:
            complaint.reply_text = text
            complaint.replied_by_id = admin_user.id if admin_user else None
            complaint.replied_at = datetime.utcnow()
            await session.commit()

    feedback_chat_id = data.get("reply_feedback_chat_id")
    feedback_message_id = data.get("reply_feedback_message_id")
    if feedback_chat_id and feedback_message_id:
        try:
            orig_msg = await message.bot.get_message(chat_id=int(feedback_chat_id), message_id=int(feedback_message_id))
            base_text = getattr(orig_msg, "html_text", "") or orig_msg.text or ""
            clean_base = base_text.replace("\n\n<b>Статус:</b> ⏳ Адміністратор пише відповідь...", "").rstrip()
            await message.bot.edit_message_text(
                chat_id=int(feedback_chat_id),
                message_id=int(feedback_message_id),
                text=f"{clean_base}\n\n<b>Статус:</b> ✅ Відповідь надіслана адміністратором.",
                reply_markup=None,
            )
        except Exception:
            pass

    await state.clear()
    await message.answer("Відповідь надіслана учню.", reply_markup=None)


@router.callback_query(F.data.startswith("reply_to_user:"))
async def reply_to_user_callback(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await callback.answer("Недостатньо прав.", show_alert=True)
        return

    try:
        _, user_id_str, complaint_id_str = callback.data.split(":", 2)
        user_id = int(user_id_str)
        complaint_id = int(complaint_id_str)
    except (ValueError, TypeError):
        try:
            _, user_id_str = callback.data.split(":", 1)
            user_id = int(user_id_str)
            complaint_id = None
        except (ValueError, TypeError):
            await callback.answer("Некоректні дані відповіді.", show_alert=True)
            return

    user = await get_user_by_telegram_id(session, user_id)
    target_name = f"{user.first_name} {user.last_name}".strip() if user else f"учень (tg {user_id})"

    await state.update_data(
        reply_target_user_id=user_id,
        reply_complaint_id=complaint_id,
        reply_target_name=target_name,
        reply_feedback_chat_id=callback.message.chat.id,
        reply_feedback_message_id=callback.message.message_id,
    )
    
    try:
        base_text = getattr(callback.message, "html_text", "") or callback.message.text or ""
        clean_base = base_text.rstrip()
        await callback.message.edit_text(
            f"{clean_base}\n\n<b>Статус:</b> ⏳ Адміністратор пише відповідь...",
            reply_markup=None,
        )
    except Exception:
        pass
    
    await state.set_state(FeedbackReplyStates.waiting_message)
    await callback.message.answer(
        f"✏️ Напиши відповідь для <b>{target_name}</b>:",
        reply_markup=None,
    )
    await callback.answer()


@router.callback_query(F.data.startswith("reject_feedback:"))
async def reject_feedback_callback(
    callback: CallbackQuery,
    state: FSMContext,
    session: AsyncSession,
    role: str,
) -> None:
    if not _ensure_admin(role):
        await callback.answer("Недостатньо прав.", show_alert=True)
        return

    try:
        _, user_id_str, complaint_id_str = callback.data.split(":", 2)
        user_id = int(user_id_str)
        complaint_id = int(complaint_id_str)
    except (ValueError, TypeError):
        await callback.answer("Некоректні дані відхилення.", show_alert=True)
        return

    admin_user = await get_user_by_telegram_id(session, callback.from_user.id)
    if complaint_id:
        complaint = await session.get(Complaint, complaint_id)
        if complaint:
            complaint.reply_text = "[відхилено адміністратором]"
            complaint.replied_by_id = admin_user.id if admin_user else None
            complaint.replied_at = datetime.utcnow()
            await session.commit()

    try:
        base_text = getattr(callback.message, "html_text", "") or callback.message.text or ""
        clean_base = base_text.rstrip()
        await callback.message.edit_text(
            f"{clean_base}\n\n<b>Статус:</b> ❌ Відповідь відхилена адміністратором.",
            reply_markup=None,
        )
    except Exception:
        pass

    await callback.answer("✅ Відхилено")
    await state.clear()


@router.message(Command("backup"))
async def backup_database(
    message: Message,
    role: str,
) -> None:
    """Створити резервну копію бази даних (тільки для адміна)."""
    if not _ensure_admin(role):
        await message.answer("Ця команда доступна лише адмінам.")
        return

    project_root = Path(__file__).resolve().parents[2]
    db_path = project_root / "klasbot.db"
    if not db_path.exists():
        await message.answer("Файл бази даних не знайдено (klasbot.db).")
        return

    backups_dir = project_root / "backups"
    backups_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.utcnow().strftime("%Y%m%d-%H%M%S")
    backup_path = backups_dir / f"klasbot-backup-{timestamp}.db"

    try:
        shutil.copy2(db_path, backup_path)
    except Exception as exc:  # noqa: BLE001
        await message.answer(f"Не вдалося створити бекап: {exc!s}")
        return

    await message.answer(
        "Резервну копію бази даних створено.\n"
        f"Файл: <code>{backup_path.name}</code>"
    )

