import logging
from datetime import datetime, timezone

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message
from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import get_config
from ..database.crud import (
    create_user,
    get_active_ban_for_user,
    get_user_by_telegram_id,
    get_user_by_parent_token,
    get_ratings_monthly,
    get_ratings_semester,
)
from ..database.models import User
from ..keyboards.buttons import (
    admin_approve_keyboard,
    admin_menu_keyboard,
    main_menu_keyboard,
    registration_choice_keyboard,
)


router = Router(name="common")


class RegistrationStates(StatesGroup):
    waiting_name = State()


@router.message(CommandStart())
async def cmd_start(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    is_admin: bool,
) -> None:
    await state.clear()

    # Перегляд для батьків: /start parent_<token>
    parts = (message.text or "").strip().split(maxsplit=1)
    if len(parts) > 1 and parts[1].startswith("parent_"):
        token = parts[1][7:]
        child = await get_user_by_parent_token(session, token)
        if child:
            from ..rewards import get_level_from_points
            points_val = float(child.points or 0.0)
            level_name, _ = get_level_from_points(points_val)
            now = datetime.now(timezone.utc)
            month_label = now.strftime("%Y-%m")
            semester = "S1" if now.month <= 6 else "S2"
            semester_label = f"{now.year}-{semester}"
            monthly_rows = list(await get_ratings_monthly(session, month_label))
            semester_rows = list(await get_ratings_semester(session, semester_label))
            month_place = "—"
            sem_place = "—"
            for idx, (u, _) in enumerate(monthly_rows, start=1):
                if u.id == child.id:
                    month_place = str(idx)
                    break
            for idx, (u, _) in enumerate(semester_rows, start=1):
                if u.id == child.id:
                    sem_place = str(idx)
                    break
            text = (
                f"👤 <b>Дитина</b>: {child.last_name} {child.first_name}\n"
                f"🏆 Рівень: {level_name}\n"
                f"💰 Золото: {(child.gold or 0):.2f}\n"
                f"⭐ Очки: {points_val:.1f}\n"
                f"📅 Місце за місяць: {month_place}\n"
                f"📘 Місце за семестр: {sem_place}"
            )
            await message.answer(text)
            return
        await message.answer("Посилання недійсне або закінчився термін дії.")
        return

    user = await get_user_by_telegram_id(session, message.from_user.id)

    # Якщо користувача ще немає в системі — пропонуємо авторизацію або гостьовий режим
    if user is None:
        await message.answer(
            "Привіт! Я КласБот 🎓\n"
            "Допомагаю мотивувати учнів 5-го класу.\n\n"
            "Обери, як продовжити:",
            reply_markup=registration_choice_keyboard(),
        )
        return

    # Якщо вже є запис про користувача
    active_ban = await get_active_ban_for_user(session, user)
    if active_ban is not None:
        until_text = active_ban.until.strftime("%Y-%m-%d %H:%M")
        await message.answer(
            "Твій доступ тимчасово обмежено.\n"
            f"Бан діє до: <b>{until_text}</b>.\n"
            "Якщо це помилка — звернися до вчителя."
        )
        return

    if user.status == "pending":
        await message.answer(
            "Твій запит на реєстрацію вже на розгляді.\n"
            "Очікуй підтвердження від вчителя.",
        )
        return

    if user.status == "blocked":
        # Дозволяємо повторну подачу запиту на реєстрацію або перегляд як гість
        await message.answer(
            "Твій попередній акаунт зараз неактивний.\n"
            "Якщо хочеш знову приєднатись до системи — обери варіант нижче:",
            reply_markup=registration_choice_keyboard(),
        )
        return

    # Гостьовий режим: при /start знову пропонуємо обрати роль
    if user.role == "guest" and not is_admin:
        await message.answer(
            "Ти зараз переглядаєш КласБот як гість.\n"
            "Можеш залишитись у гостьовому режимі або авторизуватись як учень.",
            reply_markup=registration_choice_keyboard(),
        )
        return

    # active користувач (учень або гість)
    await message.answer(
        "Радий знову тебе бачити в КласБоті! 🎓\n"
        "Обери дію з меню нижче.",
        reply_markup=main_menu_keyboard(is_admin=is_admin),
    )


@router.message(Command("help"))
async def cmd_help(
    message: Message,
    is_admin: bool,
) -> None:
    """Пояснення, як працює КласБот."""
    lines: list[str] = [
        "🎓 <b>КласБот — що це?</b>",
        "",
        "КласБот перетворює навчання та поведінку на гру:",
        "• учні отримують <b>Золото</b> та <b>Очки</b> за оцінки, поведінку та активність;",
        "• <b>Золото</b> можна витрачати в магазині нагород;",
        "• <b>Очки</b> формують рейтинг класу за місяць і семестр.",
        "",
        "👣 <b>Як почати користуватися</b>",
        "1. Натисни /start.",
        "2. Обери «Авторизуватись» та введи <b>Прізвище та Ім’я</b>.",
        "3. Дочекайся підтвердження від вчителя.",
        "",
        "📌 <b>Головні кнопки меню учня</b>",
        "• <b>👤 Особистий кабінет</b> — твій ПІБ, баланс золота й очок, місце в рейтингу.",
        "• <b>⚜️ Мої транзакції</b> — останні нарахування та списання.",
        "• <b>🏪 Крамничка</b> — обрати призи за золото.",
        "• <b>📚 Подати оцінку</b> — надіслати оцінку вчителю для нарахування.",
        "• <b>📊 Рейтинг</b> — топ учнів за місяць та семестр.",
        "• <b>💰 Копілка класу</b> — спільний фонд класу, куди можна надіслати золото.",
        "• <b>📩 Повідомлення вчителю</b> — скарга або пропозиція для вчителя.",
        "",
        "❌ <b>Як скасувати дію</b>",
        "— Натисни «❌ Скасувати» або введи команду /cancel.",
    ]

    if is_admin:
        lines.extend(
            [
                "",
                "ℹ️ <b>Для повного списку адмін-команд введи /info</b>.",
            ]
        )

    await message.answer("\n".join(lines))


@router.message(Command("info"))
async def cmd_info(
    message: Message,
    is_admin: bool,
) -> None:
    """Список усіх основних адмін-команд з описом (тільки для вчителя)."""
    if not is_admin:
        await message.answer("Команда /info доступна лише вчителю (адміну).")
        return

    lines: list[str] = [
        "🧑‍🏫 <b>Адмін-команди КласБот</b>",
        "",
        "<b>Базове керування</b>",
        "• <b>/start</b> — запуск бота, повторний вхід.",
        "• <b>/menu</b> — відкрити головне меню.",
        "• <b>/admin</b> — відкрити адмін-меню.",
        "• <b>/help</b> — коротка довідка для учнів.",
        "• <b>/info</b> — ця довідка по адмін-командам.",
        "• <b>/cancel</b> — скасувати поточну дію.",
        "",
        "<b>Нарахування золота та очок</b>",
        "• <b>/give</b> — нарахувати/списати <b>золото + очки</b> одному учню.",
        "• <b>/karma</b> — нарахувати/списати <b>лише очки</b> одному учню.",
        "• <b>/wgive</b> — нарахувати/списати <b>золото + очки</b> всім активним учням.",
        "• <b>/wkarma</b> — нарахувати/списати <b>лише очки</b> всім активним учням.",
        "",
        "<b>Учні та їх історія</b>",
        "• <b>/users</b> — список учнів, їх статус та баланси.",
        "• <b>/user_history</b> — останні транзакції конкретного учня.",
        "• <b>/del_user</b> — деактивувати (мʼяко видалити) учня за ID.",
        "",
        "<b>Крамничка нагород</b>",
        "• <b>/add_item</b> — додати новий товар до магазину.",
        "• <b>/items</b> — список усіх товарів магазину.",
        "• <b>/item</b> — деталі конкретного товару та керування ним.",
        "",
        "<b>Копілка класу</b>",
        "• <b>/fund</b> — змінити баланс копілки класу (поповнення або витрата).",
        "",
        "<b>Бани</b>",
        "• <b>/ban</b> — тимчасово забанити учня на вибраний час.",
        "• <b>/unban</b> — достроково зняти тимчасовий бан з учня.",
        "",
        "<b>Розсилки та сервіс</b>",
        "• <b>/broadcast</b> — розсилка повідомлень, домашніх завдань або опитування.",
        "• <b>/backup</b> — створити резервну копію бази даних.",
    ]

    await message.answer("\n".join(lines))


@router.message(Command("menu"))
async def cmd_menu(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    is_admin: bool,
) -> None:
    """Відкрити головне меню для авторизованих користувачів."""
    await state.clear()

    user = await get_user_by_telegram_id(session, message.from_user.id)
    if user is None:
        await message.answer(
            "Спочатку обери, як продовжити:",
            reply_markup=registration_choice_keyboard(),
        )
        return

    active_ban = await get_active_ban_for_user(session, user)
    if active_ban is not None:
        until_text = active_ban.until.strftime("%Y-%m-%d %H:%M")
        await message.answer(
            "Твій доступ тимчасово обмежено.\n"
            f"Бан діє до: <b>{until_text}</b>.\n"
            "Якщо це помилка — звернися до вчителя."
        )
        return

    if user.status == "pending":
        await message.answer(
            "Твій запит на реєстрацію вже на розгляді.\n"
            "Очікуй підтвердження від вчителя."
        )
        return

    if user.status == "blocked":
        await message.answer(
            "Твій запит на реєстрацію було відхилено.\n"
            "Якщо це помилка — звернися до вчителя."
        )
        return

    await message.answer(
        "Меню відкрите.",
        reply_markup=main_menu_keyboard(is_admin=is_admin),
    )


@router.message(Command("admin"))
async def cmd_admin(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    is_admin: bool,
) -> None:
    """Явна команда для відкриття адмін-меню."""
    if not is_admin:
        await message.answer("Ця команда доступна лише адмінам.")
        return
    await state.clear()

    # Окрема панель з адмін-діями
    await message.answer(
        "Адмін-панель відкрита.",
        reply_markup=admin_menu_keyboard(),
    )


@router.message(F.text == "⬅️ До меню учня")
async def back_to_user_menu(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    is_admin: bool,
) -> None:
    """Повернення з адмін-панелі до звичайного меню."""
    await cmd_menu(message=message, state=state, session=session, is_admin=is_admin)



@router.message(F.text == "Авторизуватись")
async def start_authorization(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
) -> None:
    existing = await get_user_by_telegram_id(session, message.from_user.id)
    # Гість (role=guest) може подати запит на авторизацію як учень
    if existing and existing.status == "active" and existing.role != "guest":
        await message.answer(
            "Ти вже авторизований у системі.",
            reply_markup=main_menu_keyboard(is_admin=False),
        )
        return

    await state.set_state(RegistrationStates.waiting_name)
    await message.answer(
        "Введи, будь ласка, <b>Прізвище та Ім'я</b> (наприклад: <i>Шевченко Тарас</i>)."
    )


@router.message(RegistrationStates.waiting_name)
async def registration_enter_name(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    bot: Bot,
) -> None:
    full_name = (message.text or "").strip()
    if not full_name or len(full_name.split()) < 2:
        await message.answer(
            "Будь ласка, введи <b>Прізвище та Ім'я</b> повністю."
        )
        return

    parts = full_name.split()
    # Нормалізація регістру: перша літера велика, решта малі (ПІБ як у документі)
    last_name = parts[0].strip().title() if parts else ""
    first_name = " ".join(p.strip().title() for p in parts[1:]) if len(parts) > 1 else ""

    cfg = get_config()

    # Перевіряємо, чи є такий учень уже в БД (будь-який статус, окрім заблокованих),
    # без урахування регістру та з урахуванням українських літер (фільтрація в Python).
    stmt: Select[tuple[User]] = select(User).where(
        User.role == "student",
        User.status != "blocked",
    )
    result = await session.execute(stmt)
    all_active = result.scalars().all()
    first_lower = first_name.lower()
    last_lower = last_name.lower()
    existing_same = next(
        (
            u
            for u in all_active
            if (u.first_name or "").lower() == first_lower and (u.last_name or "").lower() == last_lower
        ),
        None,
    )

    # Якщо цей Telegram ID вже є в БД — оновлюємо запис, щоб не порушувати unique telegram_id
    existing_by_tg = await get_user_by_telegram_id(session, message.from_user.id)

    # Логіка повторної авторизації:
    # 1) Якщо є учень з таким самим ПІБ (existing_same) і для поточного telegram_id
    #    ще немає запису (existing_by_tg is None або це той самий учень) — ПЕРЕВИКОРИСТОВУЄМО
    #    наявний запис учня: просто оновлюємо його telegram_id та ПІБ, статус ставимо pending.
    #    Це запобігає дублюванню учнів з однаковим ПІБ та балансу.
    # 2) Якщо запис з таким telegram_id вже є (existing_by_tg) — оновлюємо його як і раніше.
    # 3) Інакше створюємо нового користувача зі статусом pending.
    if existing_same is not None and (
        existing_by_tg is None or existing_by_tg.id == existing_same.id
    ):
        # Прив'язуємо новий Telegram до вже існуючого учня (повторна авторизація)
        user_to_update = existing_same
        user_to_update.telegram_id = message.from_user.id
        user_to_update.first_name = first_name
        user_to_update.last_name = last_name
        user_to_update.role = "student"
        user_to_update.status = "pending"
        await session.commit()
        new_user = user_to_update
    elif existing_by_tg is not None:
        existing_by_tg.first_name = first_name
        existing_by_tg.last_name = last_name
        existing_by_tg.role = "student"
        existing_by_tg.status = "pending"
        await session.commit()
        new_user = existing_by_tg
    else:
        # Створюємо нового користувача зі статусом pending
        new_user = await create_user(
            session=session,
            telegram_id=message.from_user.id,
            first_name=first_name,
            last_name=last_name,
            role="student",
            status="pending",
        )

    username_part = (
        f"@{message.from_user.username}" if message.from_user.username else "немає"
    )

    if cfg.log_chat_id:
        if existing_same:
            # Повторна авторизація — теж показуємо кнопки підтвердження/відхилення
            log_text = (
                "🔁 <b>Повторна авторизація учня</b>\n"
                f"ПІБ: <b>{last_name} {first_name}</b>\n"
                f"Telegram: {username_part} (id: <code>{message.from_user.id}</code>)\n"
                f"User ID: <code>{new_user.id}</code>"
            )
            await bot.send_message(
                chat_id=cfg.log_chat_id,
                text=log_text,
                reply_markup=admin_approve_keyboard(new_user.id),
            )
        else:
            # Нова авторизація з inline-кнопками для адміна
            log_text = (
                "🆕 <b>Новий запит на реєстрацію</b>\n"
                f"ПІБ: <b>{last_name} {first_name}</b>\n"
                f"Telegram: {username_part} (id: <code>{message.from_user.id}</code>)\n"
                f"User ID: <code>{new_user.id}</code>"
            )
            await bot.send_message(
                chat_id=cfg.log_chat_id,
                text=log_text,
                reply_markup=admin_approve_keyboard(new_user.id),
            )

    await state.clear()
    await message.answer(
        "Запит на реєстрацію відправлено.\n"
        "Очікуй, будь ласка, підтвердження від вчителя."
    )


@router.message(F.text == "Переглянути як гість")
async def view_as_guest(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    is_admin: bool,
) -> None:
    await state.clear()

    user = await get_user_by_telegram_id(session, message.from_user.id)
    if user is None:
        await create_user(
            session=session,
            telegram_id=message.from_user.id,
            first_name=message.from_user.first_name or "Гість",
            last_name=message.from_user.last_name,
            role="guest",
            status="active",
        )
    elif user.status == "active" and user.role == "student":
        # Вже активний учень — показуємо повне меню
        await message.answer(
            "Ти вже зареєстрований як учень. Ось твоє меню.",
            reply_markup=main_menu_keyboard(is_admin=is_admin),
        )
        return

    await message.answer(
        "Ти переглядаєш КласБот як гість.\n"
        "Деякі функції можуть бути недоступні.",
        reply_markup=main_menu_keyboard(is_admin=False),
    )


@router.callback_query(F.data.startswith("approve_user:"))
async def approve_user_callback(
    callback: CallbackQuery,
    session: AsyncSession,
    is_admin: bool,
) -> None:
    if not is_admin:
        await callback.answer("Недостатньо прав для цієї дії.", show_alert=True)
        return

    try:
        _, user_id_str = callback.data.split(":", 1)
        user_id = int(user_id_str)
    except (ValueError, AttributeError):
        await callback.answer("Некоректні дані.", show_alert=True)
        return

    user = await session.get(User, user_id)
    if not user:
        await callback.answer("Користувача не знайдено.", show_alert=True)
        return

    user.status = "active"
    await session.commit()

    # Повідомляємо учня
    try:
        await callback.bot.send_message(
            chat_id=user.telegram_id,
            text=(
                "✅ Твій акаунт у КласБот активовано!\n"
                "Для подального користування всіма можливостями бота введіть команду /menu ."
            ),
        )
    except Exception as e:
        logging.warning("Не вдалось надіслати повідомлення учню %s: %s", user.telegram_id, e)

    if callback.message:
        await callback.message.edit_text(
            callback.message.html_text + "\n\n✅ Запит підтверджено."
        )

    await callback.answer("Учня підтверджено.")


@router.callback_query(F.data.startswith("reject_user:"))
async def reject_user_callback(
    callback: CallbackQuery,
    session: AsyncSession,
    is_admin: bool,
) -> None:
    if not is_admin:
        await callback.answer("Недостатньо прав для цієї дії.", show_alert=True)
        return

    try:
        _, user_id_str = callback.data.split(":", 1)
        user_id = int(user_id_str)
    except (ValueError, AttributeError):
        await callback.answer("Некоректні дані.", show_alert=True)
        return

    user = await session.get(User, user_id)
    if not user:
        await callback.answer("Користувача не знайдено.", show_alert=True)
        return

    user.status = "blocked"
    await session.commit()

    # Повідомляємо учня
    try:
        await callback.bot.send_message(
            chat_id=user.telegram_id,
            text=(
                "❌ На жаль, твій запит на реєстрацію у КласБот було відхилено.\n"
                "Якщо ти вважаєш, що це помилка — звернися до вчителя."
            ),
        )
    except Exception as e:
        logging.warning("Не вдалось надіслати повідомлення учню %s: %s", user.telegram_id, e)

    if callback.message:
        await callback.message.edit_text(
            callback.message.html_text + "\n\n❌ Запит відхилено."
        )

    await callback.answer("Запит відхилено.")


@router.message(F.text == "❌ Скасувати")
@router.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext, is_admin: bool) -> None:
    current_state = await state.get_state()
    if current_state and isinstance(current_state, str) and current_state.startswith("FeedbackReplyStates"):
        await state.clear()
        await message.answer("Відповідь скасовано.", reply_markup=admin_menu_keyboard() if is_admin else main_menu_keyboard(is_admin=False))
        return

    await state.clear()
    text = "Дію скасовано. Повертаємось до адмін-панелі." if is_admin else "Дію скасовано. Повертаємось до головного меню."
    markup = admin_menu_keyboard() if is_admin else main_menu_keyboard(is_admin=False)
    await message.answer(text, reply_markup=markup)

