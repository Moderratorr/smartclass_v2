from __future__ import annotations

from datetime import datetime, timezone, date, timedelta
from typing import Sequence
import secrets

from sqlalchemy import Select, delete, desc, event, func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from ..config import get_config
from .models import (
    Base,
    Achievement,
    ClassFund,
    Complaint,
    FundGoalOption,
    FundGoalVote,
    FundGoalVoteChoice,
    Grade,
    PointLog,
    PromoPeriod,
    Purchase,
    RatingSnapshot,
    ReasonTemplate,
    ShopItem,
    Student,
    Subject,
    Transaction,
    User,
    UserAchievement,
    UserBan,
    ParentToken,
)


def _get_db_url() -> str:
    """URL БД з config (дозволяє змінити через .env)."""
    return get_config().db_url


engine = create_async_engine(
    _get_db_url(),
    echo=False,
    future=True,
    pool_pre_ping=True,  # перевірка з'єднання перед використанням (усуває затримки після простою)
    pool_recycle=300,    # оновлення з'єднань кожні 5 хв
)


@event.listens_for(engine.sync_engine, "connect")
def _set_sqlite_pragma(dbapi_conn, connection_record):
    """Увімкнути foreign keys для SQLite (потрібно для ON DELETE CASCADE)."""
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


async_session_factory = async_sessionmaker(engine, expire_on_commit=False)


async def _seed_achievements(session: AsyncSession) -> None:
    """Створити досягнення за замовчуванням, якщо їх ще немає."""
    result = await session.execute(select(func.count(Achievement.id)))
    if (result.scalar_one() or 0) > 0:
        return
    defaults = [
        ("first_grade", "Перша оцінка", "Подав першу оцінку в КласБот", "📝"),
        ("grades_10", "Десять оцінок", "Подав 10 оцінок за місяць", "📚"),
        ("top3_month", "Топ-3 місяця", "Потрапив у трійку кращих за місяць", "🥉"),
        ("top3_semester", "Топ-3 семестру", "Потрапив у трійку кращих за семестр", "🥈"),
        ("first_purchase", "Перша покупка", "Зробив першу покупку в крамничці", "🛒"),
        ("fund_donor", "Друг копілки", "Зробив внесок у копілку класу", "💰"),
        ("streak_7", "Тиждень підряд", "7 днів підряд з поданими оцінками", "🔥"),
        ("legend", "Легенда", "Досяг максимального рівня", "👑"),
    ]
    for code, name_uk, description_uk, emoji in defaults:
        session.add(
            Achievement(code=code, name_uk=name_uk, description_uk=description_uk, emoji=emoji)
        )
    await session.commit()


async def init_db() -> None:
    """Create all tables on startup."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # Додати нові колонки до users, якщо їх ще немає (для існуючих БД)
    async with async_session_factory() as session:
        try:
            await session.execute(
                text("ALTER TABLE users ADD COLUMN last_grade_date DATE")
            )
            await session.commit()
        except Exception:
            await session.rollback()
        try:
            await session.execute(
                text("ALTER TABLE users ADD COLUMN current_streak INTEGER DEFAULT 0")
            )
            await session.commit()
        except Exception:
            await session.rollback()

    # Для старих баз: додати поля для зворотного зв'язку в complaints
    async with async_session_factory() as session:
        try:
            existing_columns = {
                row[1]
                for row in (
                    await session.execute(text("PRAGMA table_info(complaints)"))
                ).all()
            }
            for column_name, column_sql in {
                "reply_text": "TEXT",
                "replied_by_id": "INTEGER",
                "replied_at": "DATETIME",
            }.items():
                if column_name not in existing_columns:
                    await session.execute(
                        text(f"ALTER TABLE complaints ADD COLUMN {column_name} {column_sql}")
                    )
            await session.commit()
        except Exception:
            await session.rollback()

    # Видалити сирітські покупки (item_id на неіснуючий товар) — залишки з минулих помилок
    async with async_session_factory() as session:
        await session.execute(
            text("DELETE FROM purchases WHERE item_id NOT IN (SELECT id FROM shop_items)")
        )
        await session.commit()

    async with async_session_factory() as session:
        await _seed_achievements(session)
        await _seed_reason_templates(session)


async def _seed_reason_templates(session: AsyncSession) -> None:
    """Додати кілька шаблонів причин за замовчуванням."""
    result = await session.execute(select(func.count(ReasonTemplate.id)))
    if (result.scalar_one() or 0) > 0:
        return
    for i, text in enumerate([
        "Оцінка з уроку",
        "Активність на уроці",
        "Домашнє завдання",
        "Контрольна робота",
        "Підсумкова оцінка",
    ]):
        session.add(ReasonTemplate(text=text, sort_order=i))
    await session.commit()


async def db_keepalive() -> None:
    """Легкий запит до БД для підтримки з'єднань у активному стані (усуває затримки після простою)."""
    async with async_session_factory() as session:
        await session.execute(text("SELECT 1"))


async def get_session() -> AsyncSession:
    async with async_session_factory() as session:
        yield session


async def get_or_create_student(
    session: AsyncSession, user_id: int, full_name: str
) -> Student:
    stmt: Select[tuple[Student]] = select(Student).where(Student.user_id == user_id)
    result = await session.execute(stmt)
    student = result.scalar_one_or_none()

    if student is None:
        student = Student(user_id=user_id, full_name=full_name)
        session.add(student)
        await session.commit()
        await session.refresh(student)

    return student


async def add_points(
    session: AsyncSession, student: Student, delta: int, reason: str
) -> PointLog:
    log = PointLog(student_id=student.id, delta=delta, reason=reason)
    session.add(log)
    await session.commit()
    await session.refresh(log)
    return log


async def get_student_total_points(session: AsyncSession, student: Student) -> int:
    stmt = select(func.coalesce(func.sum(PointLog.delta), 0)).where(
        PointLog.student_id == student.id
    )
    result = await session.execute(stmt)
    total = result.scalar_one()
    return int(total or 0)


async def get_top_students(
    session: AsyncSession, limit: int = 10
) -> Sequence[tuple[Student, int]]:
    points_sum = func.coalesce(func.sum(PointLog.delta), 0).label("total_points")

    stmt = (
        select(Student, points_sum)
        .join(PointLog, PointLog.student_id == Student.id, isouter=True)
        .group_by(Student.id)
        .order_by(desc(points_sum))
        .limit(limit)
    )

    result = await session.execute(stmt)
    return result.all()


# --- New CRUD for extended models ---


async def get_user_by_telegram_id(
    session: AsyncSession, telegram_id: int
) -> User | None:
    """Return user by Telegram ID or None."""
    stmt: Select[tuple[User]] = select(User).where(User.telegram_id == telegram_id)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def create_user(
    session: AsyncSession,
    telegram_id: int,
    first_name: str,
    last_name: str | None = None,
    role: str = "student",
    status: str = "active",
) -> User:
    """Create a new user in the system."""
    user = User(
        telegram_id=telegram_id,
        first_name=first_name,
        last_name=last_name,
        role=role,
        status=status,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


async def get_active_ban_for_user(
    session: AsyncSession,
    user: User,
) -> UserBan | None:
    """Повертає активний тимчасовий бан, якщо він ще не минув."""
    now = datetime.now(timezone.utc)
    stmt: Select[tuple[UserBan]] = (
        select(UserBan)
        .where(UserBan.user_id == user.id, UserBan.until > now)
        .order_by(UserBan.until.desc())
        .limit(1)
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def create_temp_ban(
    session: AsyncSession,
    user: User,
    hours: int,
    reason: str | None = None,
) -> UserBan:
    """Створити тимчасовий бан користувача на вказану кількість годин."""
    from datetime import timedelta

    now = datetime.now(timezone.utc)
    # Деактивуємо попередні активні бани цього користувача
    stmt_old: Select[tuple[UserBan]] = select(UserBan).where(UserBan.user_id == user.id)
    result_old = await session.execute(stmt_old)
    modified = False
    for old in result_old.scalars().all():
        if old.until > now:
            old.until = now
            modified = True
    if modified:
        await session.commit()

    ban_until = now + timedelta(hours=max(hours, 1))
    ban = UserBan(user_id=user.id, until=ban_until, reason=reason)
    session.add(ban)
    await session.commit()
    await session.refresh(ban)
    return ban


async def update_user_balance(
    session: AsyncSession,
    user: User,
    gold_delta: float = 0.0,
    points_delta: float = 0.0,
) -> User:
    """Increment user's gold/points balances and persist changes."""
    user.gold = (user.gold or 0.0) + gold_delta
    user.points = (user.points or 0.0) + points_delta

    await session.commit()
    await session.refresh(user)
    return user


async def add_transaction(
    session: AsyncSession,
    user: User,
    gold_change: float,
    points_change: float,
    type: str,
    description: str,
    confirmed_by: User | None = None,
    update_balance: bool = True,
) -> Transaction:
    """Add transaction row and optionally update user's balance."""
    tx = Transaction(
        user_id=user.id,
        gold_change=gold_change,
        points_change=points_change,
        type=type,
        description=description,
        confirmed_by_id=confirmed_by.id if confirmed_by else None,
    )
    session.add(tx)

    if update_balance:
        user.gold = (user.gold or 0.0) + gold_change
        user.points = (user.points or 0.0) + points_change

    await session.commit()
    await session.refresh(tx)
    return tx


async def get_user_transactions(
    session: AsyncSession,
    user: User,
    limit: int = 50,
) -> Sequence[Transaction]:
    """Return latest user's transactions, newest first."""
    stmt: Select[tuple[Transaction]] = (
        select(Transaction)
        .where(Transaction.user_id == user.id)
        .order_by(desc(Transaction.created_at))
        .limit(limit)
    )
    result = await session.execute(stmt)
    return result.scalars().all()


async def reset_user_progress_and_history(session: AsyncSession) -> dict[str, int]:
    """Скинути золото, очки, транзакції, статистику та баланс копілки.

    Залишає користувачів і товари у магазині.
    """
    await session.execute(update(User).where(User.role == "student").values(gold=0.0, points=0.0))
    await session.execute(delete(Transaction))
    await session.execute(delete(RatingSnapshot))
    await session.execute(delete(ClassFund))
    await session.execute(delete(Grade))
    await session.execute(delete(Purchase))
    await session.execute(delete(UserAchievement))
    await session.execute(delete(UserBan))
    await session.execute(delete(ParentToken))
    await session.commit()

    return {
        "users_reset": 0,
        "transactions_deleted": 0,
        "stats_deleted": 0,
        "class_fund_deleted": 0,
    }


def _parse_month_period(period_label: str) -> tuple[datetime, datetime]:
    year_str, month_str = period_label.split("-", 1)
    year = int(year_str)
    month = int(month_str)
    start = datetime(year, month, 1, tzinfo=timezone.utc)
    if month == 12:
        end = datetime(year + 1, 1, 1, tzinfo=timezone.utc)
    else:
        end = datetime(year, month + 1, 1, tzinfo=timezone.utc)
    return start, end


def _parse_semester_period(period_label: str) -> tuple[datetime, datetime]:
    year_str, sem_part = period_label.split("-", 1)
    year = int(year_str)
    sem_code = str(sem_part).upper()
    if sem_code == "S1":
        start = datetime(year, 1, 1, tzinfo=timezone.utc)
        end = datetime(year, 7, 1, tzinfo=timezone.utc)
    else:
        start = datetime(year, 7, 1, tzinfo=timezone.utc)
        end = datetime(year + 1, 1, 1, tzinfo=timezone.utc)
    return start, end


async def get_ratings_monthly(
    session: AsyncSession,
    period_label: str,
) -> Sequence[tuple[User, float]]:
    """Рейтинг за конкретний місяць за сумою очок із транзакцій цього періоду."""
    start, end = _parse_month_period(period_label)
    points_alias = func.coalesce(func.sum(Transaction.points_change), 0.0).label("points")

    stmt = (
        select(User, points_alias)
        .outerjoin(
            Transaction,
            (Transaction.user_id == User.id)
            & (Transaction.created_at >= start)
            & (Transaction.created_at < end),
        )
        .where(User.role == "student", User.status == "active")
        .group_by(User.id)
        .order_by(desc(points_alias), User.last_name, User.first_name)
    )

    result = await session.execute(stmt)
    return result.all()


async def get_ratings_semester(
    session: AsyncSession,
    period_label: str,
) -> Sequence[tuple[User, float]]:
    """Рейтинг за конкретний семестр за сумою очок із транзакцій цього періоду."""
    start, end = _parse_semester_period(period_label)
    points_alias = func.coalesce(func.sum(Transaction.points_change), 0.0).label("points")

    stmt = (
        select(User, points_alias)
        .outerjoin(
            Transaction,
            (Transaction.user_id == User.id)
            & (Transaction.created_at >= start)
            & (Transaction.created_at < end),
        )
        .where(User.role == "student", User.status == "active")
        .group_by(User.id)
        .order_by(desc(points_alias), User.last_name, User.first_name)
    )

    result = await session.execute(stmt)
    return result.all()


async def get_top_users_by_month_points(
    session: AsyncSession,
    year: int,
    month: int,
    limit: int = 5,
) -> Sequence[tuple[User, float]]:
    """Топ учнів за сумою набраних очок за вказаний місяць (з транзакцій)."""
    start = datetime(year, month, 1, tzinfo=timezone.utc)
    if month == 12:
        end = datetime(year + 1, 1, 1, tzinfo=timezone.utc)
    else:
        end = datetime(year, month + 1, 1, tzinfo=timezone.utc)

    points_sum = func.coalesce(func.sum(Transaction.points_change), 0.0).label("month_points")
    stmt = (
        select(User, points_sum)
        .join(Transaction, Transaction.user_id == User.id)
        .where(
            User.role == "student",
            User.status == "active",
            Transaction.created_at >= start,
            Transaction.created_at < end,
        )
        .group_by(User.id)
        .order_by(desc(points_sum))
        .limit(limit)
    )
    result = await session.execute(stmt)
    return result.all()


async def get_top_user_by_week_points(
    session: AsyncSession,
    days: int = 7,
) -> tuple[User, float] | None:
    """Учень, який набрав найбільше очок за останні days днів. Повертає (User, points) або None."""
    from datetime import timedelta
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=days)
    points_sum = func.coalesce(func.sum(Transaction.points_change), 0.0).label("week_points")
    stmt = (
        select(User, points_sum)
        .join(Transaction, Transaction.user_id == User.id)
        .where(
            User.role == "student",
            User.status == "active",
            Transaction.created_at >= start,
            Transaction.created_at < end,
        )
        .group_by(User.id)
        .order_by(desc(points_sum))
        .limit(1)
    )
    result = await session.execute(stmt)
    row = result.one_or_none()
    if not row:
        return None
    return row[0], float(row[1] or 0)


async def create_snapshot(
    session: AsyncSession,
    user: User,
    points: float,
    period_type: str,
    period_label: str,
) -> RatingSnapshot:
    """Create rating snapshot for the user and period."""
    snapshot = RatingSnapshot(
        user_id=user.id,
        points=points,
        period_type=period_type,
        period_label=period_label,
    )
    session.add(snapshot)
    await session.commit()
    await session.refresh(snapshot)
    return snapshot


# --- Class fund ---


async def get_or_create_class_fund(session: AsyncSession) -> ClassFund:
    """Отримати або створити копілку класу (singleton)."""
    stmt: Select[tuple[ClassFund]] = select(ClassFund).order_by(ClassFund.id).limit(1)
    result = await session.execute(stmt)
    fund = result.scalar_one_or_none()
    if fund is None:
        fund = ClassFund(balance=0.0, goal_amount=None, goal_description=None)
        session.add(fund)
        await session.commit()
        await session.refresh(fund)
    return fund


# --- Shop / Purchases ---


async def get_item_reserved_count(session: AsyncSession, item_id: int) -> int:
    """Кількість зарезервованих одиниць товару (pending + approved покупки)."""
    stmt = select(func.count(Purchase.id)).where(
        Purchase.item_id == item_id,
        Purchase.status.in_(("pending", "approved")),
    )
    result = await session.execute(stmt)
    return int(result.scalar_one() or 0)


# --- Subjects management ---


async def get_all_subjects(session: AsyncSession) -> Sequence[Subject]:
    """Return all active subjects ordered by name."""
    stmt: Select[tuple[Subject]] = (
        select(Subject)
        .where(Subject.is_active.is_(True))
        .order_by(Subject.name.asc())
    )
    result = await session.execute(stmt)
    return result.scalars().all()


async def _find_subject_by_name_ci(session: AsyncSession, normalized: str) -> Subject | None:
    """Find subject by name (case-insensitive), active or inactive. Uses Python comparison so Cyrillic works in SQLite."""
    stmt: Select[tuple[Subject]] = select(Subject)
    result = await session.execute(stmt)
    lower_name = normalized.lower()
    for s in result.scalars().all():
        if (s.name or "").strip().lower() == lower_name:
            return s
    return None


async def _reactivate_subject(session: AsyncSession, existing: Subject) -> Subject:
    """Reactivate a soft-deleted subject and return it."""
    if not existing.is_active:
        existing.is_active = True
        await session.commit()
        await session.refresh(existing)
    return existing


async def create_subject(session: AsyncSession, name: str) -> Subject | None:
    """Create a new subject if it does not exist (by name). Re-activates if was soft-deleted."""
    normalized = name.strip()
    if not normalized:
        return None

    # Find by name (case-insensitive, any is_active) — Python comparison for Cyrillic in SQLite
    existing = await _find_subject_by_name_ci(session, normalized)
    if existing:
        return await _reactivate_subject(session, existing)

    try:
        subject = Subject(name=normalized, is_active=True)
        session.add(subject)
        await session.commit()
        await session.refresh(subject)
        return subject
    except IntegrityError:
        # Unique constraint: row exists (e.g. soft-deleted, or different case). Reactivate by name.
        await session.rollback()
        existing2 = await _find_subject_by_name_ci(session, normalized)
        if existing2:
            return await _reactivate_subject(session, existing2)
        raise


async def delete_subject_by_id(session: AsyncSession, subject_id: int) -> bool:
    """Soft-delete subject (mark as inactive)."""
    subject = await session.get(Subject, subject_id)
    if not subject:
        return False

    if not subject.is_active:
        return True

    subject.is_active = False
    await session.commit()
    return True


# --- Achievements ---


async def get_all_achievements(session: AsyncSession) -> Sequence[Achievement]:
    stmt = select(Achievement).order_by(Achievement.id)
    result = await session.execute(stmt)
    return result.scalars().all()


async def get_achievement_by_code(session: AsyncSession, code: str) -> Achievement | None:
    stmt = select(Achievement).where(Achievement.code == code)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_user_achievement_ids(session: AsyncSession, user_id: int) -> set[int]:
    stmt = select(UserAchievement.achievement_id).where(UserAchievement.user_id == user_id)
    result = await session.execute(stmt)
    return set(row[0] for row in result.all())


async def get_user_achievement_codes(session: AsyncSession, user_id: int) -> set[str]:
    stmt = (
        select(Achievement.code)
        .join(UserAchievement, UserAchievement.achievement_id == Achievement.id)
        .where(UserAchievement.user_id == user_id)
    )
    result = await session.execute(stmt)
    return set(row[0] for row in result.all())


async def get_user_achievements_with_details(
    session: AsyncSession, user_id: int
) -> Sequence[tuple[UserAchievement, Achievement]]:
    """Повертає список (UserAchievement, Achievement) для відображення в кабінеті."""
    stmt = (
        select(UserAchievement, Achievement)
        .join(Achievement, Achievement.id == UserAchievement.achievement_id)
        .where(UserAchievement.user_id == user_id)
        .order_by(UserAchievement.earned_at.desc())
    )
    result = await session.execute(stmt)
    return result.all()


async def add_user_achievement(
    session: AsyncSession, user_id: int, achievement_id: int
) -> UserAchievement:
    ua = UserAchievement(user_id=user_id, achievement_id=achievement_id)
    session.add(ua)
    await session.commit()
    await session.refresh(ua)
    return ua


async def ensure_achievement(
    session: AsyncSession,
    code: str,
    name_uk: str,
    description_uk: str,
    emoji: str = "🏅",
) -> Achievement:
    a = await get_achievement_by_code(session, code)
    if a:
        return a
    a = Achievement(code=code, name_uk=name_uk, description_uk=description_uk, emoji=emoji)
    session.add(a)
    await session.commit()
    await session.refresh(a)
    return a


# --- Streaks (оновлення при підтвердженні оцінки; субота/неділя — вихідні) ---


def _next_school_day(d: date) -> date:
    """Наступний навчальний день після d (субота та неділя пропускаються)."""
    from datetime import timedelta
    next_d = d + timedelta(days=1)
    if next_d.weekday() == 5:   # субота -> понеділок
        next_d += timedelta(days=2)
    elif next_d.weekday() == 6:  # неділя -> понеділок
        next_d += timedelta(days=1)
    return next_d


async def update_streak_after_grade(
    session: AsyncSession, user: User, grade_date: date
) -> None:
    """Оновити серію учня після підтвердження оцінки. Серія рахується тільки по навчальних днях (Пн–Пт)."""
    last = user.last_grade_date
    streak = user.current_streak or 0
    if last is None:
        user.last_grade_date = grade_date
        user.current_streak = 1
    elif last == grade_date:
        pass
    elif grade_date == _next_school_day(last):
        user.last_grade_date = grade_date
        user.current_streak = streak + 1
    else:
        user.last_grade_date = grade_date
        user.current_streak = 1
    await session.commit()


# --- Fund goal voting ---


async def get_active_fund_vote(session: AsyncSession) -> FundGoalVote | None:
    stmt = select(FundGoalVote).where(FundGoalVote.is_active.is_(True)).limit(1)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def create_fund_vote(
    session: AsyncSession, title: str, options: list[str]
) -> FundGoalVote:
    vote = FundGoalVote(title=title, is_active=True)
    session.add(vote)
    await session.flush()
    for i, text in enumerate(options):
        opt = FundGoalOption(vote_id=vote.id, text=text.strip(), sort_order=i)
        session.add(opt)
    await session.commit()
    await session.refresh(vote)
    return vote


async def deactivate_fund_vote(session: AsyncSession, vote_id: int) -> None:
    vote = await session.get(FundGoalVote, vote_id)
    if vote:
        vote.is_active = False
        await session.commit()


async def get_fund_vote_with_options(
    session: AsyncSession, vote_id: int
) -> tuple[FundGoalVote | None, list[FundGoalOption]]:
    vote = await session.get(FundGoalVote, vote_id)
    if not vote:
        return None, []
    stmt = select(FundGoalOption).where(FundGoalOption.vote_id == vote_id).order_by(FundGoalOption.sort_order)
    result = await session.execute(stmt)
    return vote, list(result.scalars().all())


async def get_user_fund_vote_choice(
    session: AsyncSession, vote_id: int, user_id: int
) -> FundGoalVoteChoice | None:
    stmt = select(FundGoalVoteChoice).where(
        FundGoalVoteChoice.vote_id == vote_id,
        FundGoalVoteChoice.user_id == user_id,
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def set_fund_vote_choice(
    session: AsyncSession, vote_id: int, option_id: int, user_id: int
) -> None:
    existing = await get_user_fund_vote_choice(session, vote_id, user_id)
    if existing:
        existing.option_id = option_id
    else:
        session.add(FundGoalVoteChoice(vote_id=vote_id, option_id=option_id, user_id=user_id))
    await session.commit()


async def get_fund_vote_results(
    session: AsyncSession, vote_id: int
) -> list[tuple[FundGoalOption, int]]:
    """Повертає список (option, vote_count)."""
    stmt = (
        select(FundGoalOption, func.count(FundGoalVoteChoice.id).label("cnt"))
        .outerjoin(FundGoalVoteChoice, FundGoalVoteChoice.option_id == FundGoalOption.id)
        .where(FundGoalOption.vote_id == vote_id)
        .group_by(FundGoalOption.id)
        .order_by(FundGoalOption.sort_order)
    )
    result = await session.execute(stmt)
    return [(row[0], int(row[1] or 0)) for row in result.all()]


# --- Promo period ---


async def get_active_promo(session: AsyncSession) -> PromoPeriod | None:
    now = datetime.now(timezone.utc)
    stmt = (
        select(PromoPeriod)
        .where(
            PromoPeriod.is_active.is_(True),
            PromoPeriod.start_at <= now,
            PromoPeriod.end_at >= now,
        )
        .limit(1)
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def create_promo(
    session: AsyncSession,
    name: str,
    discount_percent: float,
    start_at: datetime,
    end_at: datetime,
) -> PromoPeriod:
    p = PromoPeriod(
        name=name,
        discount_percent=discount_percent,
        start_at=start_at,
        end_at=end_at,
        is_active=True,
    )
    session.add(p)
    await session.commit()
    await session.refresh(p)
    return p


# --- Parent token ---


def _generate_token() -> str:
    return secrets.token_urlsafe(32)


async def create_parent_token(
    session: AsyncSession,
    user_id: int,
    expires_days: int | None = 90,
) -> ParentToken:
    token = _generate_token()
    expires_at = None
    if expires_days:
        expires_at = datetime.now(timezone.utc) + timedelta(days=expires_days)
    pt = ParentToken(user_id=user_id, token=token, expires_at=expires_at)
    session.add(pt)
    await session.commit()
    await session.refresh(pt)
    return pt


async def get_user_by_parent_token(
    session: AsyncSession, token: str
) -> User | None:
    now = datetime.now(timezone.utc)
    stmt = select(User).join(ParentToken).where(
        ParentToken.token == token,
        (ParentToken.expires_at.is_(None)) | (ParentToken.expires_at > now),
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


# --- Reason templates ---


async def get_reason_templates(session: AsyncSession) -> Sequence[ReasonTemplate]:
    stmt = select(ReasonTemplate).order_by(ReasonTemplate.sort_order, ReasonTemplate.id)
    result = await session.execute(stmt)
    return result.scalars().all()


async def create_reason_template(
    session: AsyncSession, text: str, sort_order: int = 0
) -> ReasonTemplate:
    rt = ReasonTemplate(text=text.strip(), sort_order=sort_order)
    session.add(rt)
    await session.commit()
    await session.refresh(rt)
    return rt


async def delete_reason_template(session: AsyncSession, template_id: int) -> bool:
    rt = await session.get(ReasonTemplate, template_id)
    if not rt:
        return False
    await session.delete(rt)
    await session.commit()
    return True


# --- Search students by name ---


async def search_students_by_name(
    session: AsyncSession, query: str, limit: int = 20
) -> Sequence[User]:
    """Пошук активних учнів за прізвищем або іменем (тільки active students)."""
    q = (query or "").strip().lower()
    if not q:
        return []
    # Завантажуємо тільки активних учнів і фільтруємо в Python для коректної роботи з кирилицею в SQLite
    stmt = (
        select(User)
        .where(User.role == "student", User.status == "active")
        .order_by(User.last_name, User.first_name)
    )
    result = await session.execute(stmt)
    all_active = result.scalars().all()
    out = []
    for u in all_active:
        last = (u.last_name or "").lower()
        first = (u.first_name or "").lower()
        if q in last or q in first:
            out.append(u)
            if len(out) >= limit:
                break
    return out


# --- Recent students for quick give (по confirmed_by з транзакцій) ---


async def get_recent_students_for_admin(
    session: AsyncSession, admin_user_id: int, limit: int = 10
) -> Sequence[User]:
    """Учні, яким адмін останнім часом нараховував очки/золото. Тільки активні учні."""
    subq = (
        select(Transaction.user_id)
        .where(Transaction.confirmed_by_id == admin_user_id)
        .order_by(desc(Transaction.created_at))
        .distinct()
        .limit(limit * 3)
    )
    subq = subq.subquery()
    stmt = (
        select(User)
        .where(
            User.id.in_(select(subq)),
            User.role == "student",
            User.status == "active",
        )
        .limit(limit)
    )
    result = await session.execute(stmt)
    seen = set()
    out = []
    for u in result.scalars().all():
        if u.id not in seen:
            seen.add(u.id)
            out.append(u)
        if len(out) >= limit:
            break
    return out


# --- Rating by subject (з Grade, сума points_earned) ---


async def get_rating_by_subject(
    session: AsyncSession, subject_name: str
) -> Sequence[tuple[User, float]]:
    points_sum = func.coalesce(func.sum(Grade.points_earned), 0.0).label("pts")
    stmt = (
        select(User, points_sum)
        .join(Grade, Grade.user_id == User.id)
        .where(
            User.role == "student",
            User.status == "active",
            Grade.subject == subject_name,
            Grade.status == "approved",
        )
        .group_by(User.id)
        .order_by(desc(points_sum))
    )
    result = await session.execute(stmt)
    return result.all()


# --- Export: повний рейтинг за місяць з транзакцій ---


async def get_monthly_rating_for_export(
    session: AsyncSession, year: int, month: int
) -> Sequence[tuple[User, float]]:
    start = datetime(year, month, 1, tzinfo=timezone.utc)
    if month == 12:
        end = datetime(year + 1, 1, 1, tzinfo=timezone.utc)
    else:
        end = datetime(year, month + 1, 1, tzinfo=timezone.utc)
    points_sum = func.coalesce(func.sum(Transaction.points_change), 0.0).label("month_pts")
    stmt = (
        select(User, points_sum)
        .join(Transaction, Transaction.user_id == User.id)
        .where(
            User.role == "student",
            User.status == "active",
            Transaction.created_at >= start,
            Transaction.created_at < end,
        )
        .group_by(User.id)
        .order_by(desc(points_sum))
    )
    result = await session.execute(stmt)
    return result.all()


# --- Звіт по учню ---


async def get_student_report(
    session: AsyncSession,
    user: User,
    subject_filter: str | None = None,
) -> dict:
    """Повертає словник: grades_by_subject, total_gold, total_points, transactions_count."""
    from collections import defaultdict

    grades_stmt = select(Grade).where(
        Grade.user_id == user.id,
        Grade.status == "approved",
    )
    if subject_filter:
        grades_stmt = grades_stmt.where(Grade.subject.ilike(f"%{subject_filter}%"))
    grades_stmt = grades_stmt.order_by(Grade.created_at.desc())
    grades_result = await session.execute(grades_stmt)
    grades_list = grades_result.scalars().all()
    by_subject = defaultdict(list)
    for g in grades_list:
        by_subject[g.subject].append(g)
    tx_count = await session.execute(
        select(func.count(Transaction.id)).where(Transaction.user_id == user.id)
    )
    return {
        "grades_by_subject": dict(by_subject),
        "total_gold": float(user.gold or 0),
        "total_points": float(user.points or 0),
        "transactions_count": int(tx_count.scalar_one() or 0),
    }

