"""Логіка перевірки та нарахування досягнень (badges)."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select

from .crud import (
    add_user_achievement,
    get_achievement_by_code,
    get_user_achievement_codes,
    get_ratings_monthly,
    get_ratings_semester,
)
from .models import Grade, User


async def check_and_award_achievements(
    session,
    user_id: int,
    context: str,
    **kwargs,
) -> list[str]:
    """
    Перевіряє умови досягнень і нараховує нові. Повертає список кодів новонарахованих.
    context: 'grade_approved' | 'purchase_approved' | 'fund_donated' | 'cabinet_view'
    """
    earned_ids = await get_user_achievement_codes(session, user_id)
    newly_awarded = []

    # Перша оцінка
    if context == "grade_approved" and "first_grade" not in earned_ids:
        a = await get_achievement_by_code(session, "first_grade")
        if a:
            await add_user_achievement(session, user_id, a.id)
            earned_ids.add("first_grade")
            newly_awarded.append("first_grade")

    # 10 оцінок за місяць
    if context == "grade_approved":
        now = datetime.now(timezone.utc)
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        stmt = (
            select(func.count(Grade.id))
            .where(
                Grade.user_id == user_id,
                Grade.status == "approved",
                Grade.created_at >= month_start,
            )
        )
        result = await session.execute(stmt)
        count = result.scalar_one() or 0
        if count >= 10 and "grades_10" not in earned_ids:
            a = await get_achievement_by_code(session, "grades_10")
            if a:
                await add_user_achievement(session, user_id, a.id)
                earned_ids.add("grades_10")
                newly_awarded.append("grades_10")

    # Серія 7 днів
    if context == "grade_approved":
        user = await session.get(User, user_id)
        if user and (user.current_streak or 0) >= 7 and "streak_7" not in earned_ids:
            a = await get_achievement_by_code(session, "streak_7")
            if a:
                await add_user_achievement(session, user_id, a.id)
                earned_ids.add("streak_7")
                newly_awarded.append("streak_7")

    # Перша покупка
    if context == "purchase_approved" and "first_purchase" not in earned_ids:
        a = await get_achievement_by_code(session, "first_purchase")
        if a:
            await add_user_achievement(session, user_id, a.id)
            newly_awarded.append("first_purchase")

    # Внесок у копілку
    if context == "fund_donated" and "fund_donor" not in earned_ids:
        a = await get_achievement_by_code(session, "fund_donor")
        if a:
            await add_user_achievement(session, user_id, a.id)
            newly_awarded.append("fund_donor")

    # Топ-3 місяця / семестру та Легенда — перевіряємо при перегляді кабінету
    if context == "cabinet_view":
        user = await session.get(User, user_id)
        if not user:
            return newly_awarded
        now = datetime.now(timezone.utc)
        month_label = now.strftime("%Y-%m")
        semester = "S1" if now.month <= 6 else "S2"
        semester_label = f"{now.year}-{semester}"
        monthly_rows = list(await get_ratings_monthly(session, month_label))
        semester_rows = list(await get_ratings_semester(session, semester_label))
        month_place = None
        sem_place = None
        for idx, (u, _) in enumerate(monthly_rows, start=1):
            if u.id == user_id:
                month_place = idx
                break
        for idx, (u, _) in enumerate(semester_rows, start=1):
            if u.id == user_id:
                sem_place = idx
                break
        if month_place is not None and month_place <= 3 and "top3_month" not in earned_ids:
            a = await get_achievement_by_code(session, "top3_month")
            if a:
                await add_user_achievement(session, user_id, a.id)
                earned_ids.add("top3_month")
                newly_awarded.append("top3_month")
        if sem_place is not None and sem_place <= 3 and "top3_semester" not in earned_ids:
            a = await get_achievement_by_code(session, "top3_semester")
            if a:
                await add_user_achievement(session, user_id, a.id)
                earned_ids.add("top3_semester")
                newly_awarded.append("top3_semester")
        from ..rewards import LEVEL_NAMES, POINTS_PER_LEVEL
        pts = float(user.points or 0)
        idx_lev = int(pts / POINTS_PER_LEVEL)
        if idx_lev >= len(LEVEL_NAMES) - 1 and "legend" not in earned_ids:
            a = await get_achievement_by_code(session, "legend")
            if a:
                await add_user_achievement(session, user_id, a.id)
                newly_awarded.append("legend")

    return newly_awarded
