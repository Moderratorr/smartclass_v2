from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)


def main_menu_keyboard(is_admin: bool) -> ReplyKeyboardMarkup:
    buttons = [
        [
            KeyboardButton(text="👤 Особистий кабінет"),
        ],
        [
            KeyboardButton(text="📌 Розклад"),
        ],
        [
            KeyboardButton(text="⚜️ Мої транзакції"),
            KeyboardButton(text="🏪 Крамничка"),
        ],
        [
            KeyboardButton(text="📚 Подати оцінку"),
            KeyboardButton(text="📊 Рейтинг"),
        ],
        [
            KeyboardButton(text="💰 Копілка класу"),
            KeyboardButton(text="📩 Повідомлення вчителю"),
        ],
    ]


    if is_admin:
        buttons.append([KeyboardButton(text="Статистика")])

    return ReplyKeyboardMarkup(
        keyboard=buttons,
        resize_keyboard=True,
        input_field_placeholder="Обери дію…",
    )


def admin_menu_keyboard() -> ReplyKeyboardMarkup:
    """Окрема панель для адміністратора з усіма ключовими діями."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="Статистика"),
            ],
            [
                KeyboardButton(text="📚 Предмети"),
                KeyboardButton(text="👥 Учні"),
            ],
            [
                KeyboardButton(text="Нарахувати золото"),
                KeyboardButton(text="Нарахувати очки"),
            ],
            [
                KeyboardButton(text="Додати товар"),
                KeyboardButton(text="Список товарів"),
            ],
            [
                KeyboardButton(text="Розсилка повідомлень"),
                KeyboardButton(text="Звіт по учню"),
            ],
            [
                KeyboardButton(text="Інше"),
            ],
            [
                KeyboardButton(text="⬅️ До меню учня"),
            ],
        ],
        resize_keyboard=True,
        input_field_placeholder="Адмін-дії…",
    )


def admin_other_keyboard() -> ReplyKeyboardMarkup:
    """Підменю «Інше»: перекази, рейтинг, експорт, промо, посилання для батьків."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="Перекази на копілку"),
                KeyboardButton(text="Рейтинг за предметом"),
            ],
            [
                KeyboardButton(text="Експорт рейтингу"),
                KeyboardButton(text="Промо-тиждень"),
            ],
            [
                KeyboardButton(text="Посилання для батьків"),
            ],
            [
                KeyboardButton(text="⬅️ Назад до адмін-меню"),
            ],
        ],
        resize_keyboard=True,
        input_field_placeholder="Інше…",
    )


def subject_manage_keyboard() -> ReplyKeyboardMarkup:
    """Клавіатура для управління предметами."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="➕ Додати предмет"),
                KeyboardButton(text="🗑 Видалити предмет"),
            ],
            [
                KeyboardButton(text="⬅️ Назад до адмін-меню"),
            ],
        ],
        resize_keyboard=True,
        input_field_placeholder="Управління предметами…",
    )


def cancel_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="❌ Скасувати")]],
        resize_keyboard=True,
    )


def registration_choice_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text="Авторизуватись"),
                KeyboardButton(text="Переглянути як гість"),
            ]
        ],
        resize_keyboard=True,
    )


def admin_approve_keyboard(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Підтвердити",
                    callback_data=f"approve_user:{user_id}",
                ),
                InlineKeyboardButton(
                    text="❌ Відхилити",
                    callback_data=f"reject_user:{user_id}",
                ),
            ]
        ]
    )


def subjects_keyboard(subjects: list[tuple[int, str]]) -> InlineKeyboardMarkup:
    """Inline-клавіатура з предметами. subjects: [(id, name), ...]. Використовує id в callback (ліміт 64 байти)."""
    if not subjects:
        subjects = []
    rows = [
        [
            InlineKeyboardButton(
                text=name,
                callback_data=f"subject:{subj_id}",
            )
        ]
        for subj_id, name in subjects
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def grade_approve_keyboard(grade_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Підтвердити оцінку",
                    callback_data=f"approve_grade:{grade_id}",
                ),
                InlineKeyboardButton(
                    text="❌ Відхилити оцінку",
                    callback_data=f"reject_grade:{grade_id}",
                ),
            ]
        ]
    )


def class_fund_keyboard(
    vote_options: list[tuple[int, str]] | None = None,
) -> InlineKeyboardMarkup:
    """Клавіатура копілки. vote_options: [(option_id, text), ...] для голосування."""
    buttons = [
        [
            InlineKeyboardButton(
                text="💰 Переказати",
                callback_data="fund_transfer:start",
            )
        ]
    ]
    if vote_options:
        for opt_id, text in vote_options:
            buttons.append([
                InlineKeyboardButton(text=text[:60], callback_data=f"fund_vote:{opt_id}")
            ])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def class_fund_confirm_keyboard(amount: float) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Підтвердити",
                    callback_data=f"fund_confirm:{amount}",
                ),
                InlineKeyboardButton(
                    text="❌ Скасувати",
                    callback_data="fund_cancel",
                ),
            ]
        ]
    )


def shop_buy_keyboard(item_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🛒 Купити",
                    callback_data=f"shop_buy:{item_id}",
                )
            ]
        ]
    )


def shop_items_keyboard(items: list[tuple[int, str]]) -> InlineKeyboardMarkup:
    """
    Клавіатура зі списком товарів.

    items: список кортежів (item_id, name).
    """
    rows: list[list[InlineKeyboardButton]] = []
    for item_id, name in items:
        rows.append(
            [
                InlineKeyboardButton(
                    text=name,
                    callback_data=f"shop_item:{item_id}",
                )
            ]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def purchase_approve_keyboard(purchase_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Підтвердити покупку",
                    callback_data=f"approve_purchase:{purchase_id}",
                ),
                InlineKeyboardButton(
                    text="❌ Відхилити покупку",
                    callback_data=f"reject_purchase:{purchase_id}",
                ),
            ]
        ]
    )


def admin_shop_item_keyboard(item_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✏️ Редагувати",
                    callback_data=f"shop_edit:{item_id}",
                ),
                InlineKeyboardButton(
                    text="🗑️ Видалити",
                    callback_data=f"shop_delete:{item_id}",
                ),
            ]
        ]
    )


def stats_menu_keyboard() -> InlineKeyboardMarkup:
    """Inline-клавіатура для вибору типу статистики."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Статистика за місяць",
                    callback_data="stats:month",
                )
            ],
            [
                InlineKeyboardButton(
                    text="Статистика за семестр",
                    callback_data="stats:semester",
                )
            ],
            [
                InlineKeyboardButton(
                    text="Анулювати за місяць",
                    callback_data="stats_reset:month",
                )
            ],
            [
                InlineKeyboardButton(
                    text="Анулювати за семестр",
                    callback_data="stats_reset:semester",
                )
            ],
        ]
    )


def stats_reset_confirm_keyboard(scope: str) -> InlineKeyboardMarkup:
    """Inline-клавіатура для підтвердження обнулення статистики."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Підтвердити обнулення",
                    callback_data=f"stats_reset_confirm:{scope}",
                ),
                InlineKeyboardButton(
                    text="❌ Скасувати",
                    callback_data=f"stats_reset_cancel:{scope}",
                ),
            ]
        ]
    )


def reset_progress_confirm_keyboard() -> InlineKeyboardMarkup:
    """Підтвердження глобального скидання прогресу."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Скинути прогрес",
                    callback_data="reset_progress_confirm",
                ),
                InlineKeyboardButton(
                    text="❌ Скасувати",
                    callback_data="reset_progress_cancel",
                ),
            ]
        ]
    )


def quick_student_keyboard(students: list) -> InlineKeyboardMarkup | None:
    """Кнопки учнів для швидкого нарахування. students: list of User."""
    rows = []
    for u in students[:15]:
        name = f"{u.last_name or ''} {u.first_name or ''}".strip() or f"ID{u.id}"
        rows.append([
            InlineKeyboardButton(
                text=name[:40],
                callback_data=f"quick_give:{u.id}",
            )
        ])
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


def reason_templates_keyboard(templates: list) -> InlineKeyboardMarkup | None:
    """Шаблони причин. templates: list of ReasonTemplate."""
    rows = [
        [InlineKeyboardButton(text=t.text[:60], callback_data=f"reason_tpl:{t.id}")]
        for t in templates[:12]
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


def student_search_keyboard(students: list) -> InlineKeyboardMarkup | None:
    """Результати пошуку учнів. students: list of User."""
    rows = []
    for u in students[:20]:
        name = f"{u.last_name or ''} {u.first_name or ''}".strip() or f"ID{u.id}"
        rows.append([
            InlineKeyboardButton(
                text=name[:40],
                callback_data=f"select_student:{u.id}",
            )
        ])
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


def parent_link_keyboard(students: list) -> InlineKeyboardMarkup | None:
    """Вибір учня для посилання для батьків. students: list of User."""
    rows = []
    for u in students[:20]:
        name = f"{u.last_name or ''} {u.first_name or ''}".strip() or f"ID{u.id}"
        rows.append([
            InlineKeyboardButton(
                text=name[:40],
                callback_data=f"parent_link:{u.id}",
            )
        ])
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


