from __future__ import annotations

from datetime import datetime, date

from sqlalchemy import (
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Student(Base):
    __tablename__ = "students"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow
    )

    points: Mapped[list["PointLog"]] = relationship(back_populates="student")


class PointLog(Base):
    __tablename__ = "points_log"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"))
    delta: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, index=True
    )

    student: Mapped[Student] = relationship(back_populates="points")


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    first_name: Mapped[str] = mapped_column(String(100))
    last_name: Mapped[str | None] = mapped_column(String(100), nullable=True)

    # guest / student / admin
    role: Mapped[str] = mapped_column(String(20), default="student")
    # pending / active / blocked
    status: Mapped[str] = mapped_column(String(20), default="pending")

    gold: Mapped[float] = mapped_column(Float, default=0.0)
    points: Mapped[float] = mapped_column(Float, default=0.0)

    # Серія днів підряд з поданими оцінками (оновлюється при підтвердженні оцінки)
    last_grade_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    current_streak: Mapped[int] = mapped_column(Integer, default=0)

    registered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow
    )

    transactions: Mapped[list["Transaction"]] = relationship(
        back_populates="user", foreign_keys="Transaction.user_id"
    )
    confirmed_transactions: Mapped[list["Transaction"]] = relationship(
        back_populates="confirmed_by_user",
        foreign_keys="Transaction.confirmed_by_id",
    )
    rating_snapshots: Mapped[list["RatingSnapshot"]] = relationship(
        back_populates="user"
    )
    purchases: Mapped[list["Purchase"]] = relationship(back_populates="user")
    grades: Mapped[list["Grade"]] = relationship(back_populates="user")
    complaints: Mapped[list["Complaint"]] = relationship(
        back_populates="user",
        foreign_keys="Complaint.user_id",
    )
    replied_complaints: Mapped[list["Complaint"]] = relationship(
        back_populates="replied_by_user",
        foreign_keys="Complaint.replied_by_id",
    )
    earned_achievements: Mapped[list["UserAchievement"]] = relationship(
        back_populates="user", order_by="UserAchievement.earned_at.desc()"
    )
    parent_tokens: Mapped[list["ParentToken"]] = relationship(
        back_populates="user", passive_deletes=True
    )


class UserBan(Base):
    __tablename__ = "user_bans"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    until: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, index=True
    )


class Transaction(Base):
    __tablename__ = "transactions"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    gold_change: Mapped[float] = mapped_column(Float, default=0.0)
    points_change: Mapped[float] = mapped_column(Float, default=0.0)

    # grade / purchase / admin / karma / fund
    type: Mapped[str] = mapped_column(String(20))

    description: Mapped[str] = mapped_column(Text)

    confirmed_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, index=True
    )

    user: Mapped[User] = relationship(
        back_populates="transactions", foreign_keys=[user_id]
    )
    confirmed_by_user: Mapped[User | None] = relationship(
        back_populates="confirmed_transactions", foreign_keys=[confirmed_by_id]
    )


class RatingSnapshot(Base):
    __tablename__ = "rating_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    points: Mapped[float] = mapped_column(Float, default=0.0)

    # month / semester / year
    period_type: Mapped[str] = mapped_column(String(20))
    # e.g. "2025-02" for month, "2025-S1" for semester etc.
    period_label: Mapped[str] = mapped_column(String(32))

    snapshot_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow
    )

    user: Mapped[User] = relationship(back_populates="rating_snapshots")


class ShopItem(Base):
    __tablename__ = "shop_items"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(150))
    description: Mapped[str] = mapped_column(Text)
    price: Mapped[float] = mapped_column(Float)

    # None => безліміт
    quantity: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # personal / class
    item_type: Mapped[str] = mapped_column(String(20))

    auto_confirm: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    purchases: Mapped[list["Purchase"]] = relationship(
        back_populates="item", passive_deletes=True
    )


class Purchase(Base):
    __tablename__ = "purchases"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    item_id: Mapped[int] = mapped_column(
        ForeignKey("shop_items.id", ondelete="CASCADE"), index=True
    )

    # pending / approved / rejected
    status: Mapped[str] = mapped_column(String(20), default="pending")

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, index=True
    )

    user: Mapped[User] = relationship(back_populates="purchases")
    item: Mapped[ShopItem] = relationship(back_populates="purchases")


class Grade(Base):
    __tablename__ = "grades"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )

    subject: Mapped[str] = mapped_column(Text)
    grade: Mapped[int] = mapped_column(Integer)

    gold_earned: Mapped[float] = mapped_column(Float, default=0.0)
    points_earned: Mapped[float] = mapped_column(Float, default=0.0)

    status: Mapped[str] = mapped_column(String(20), default="pending")

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, index=True
    )

    user: Mapped[User] = relationship(back_populates="grades")


class ClassFund(Base):
    __tablename__ = "class_fund"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    balance: Mapped[float] = mapped_column(Float, default=0.0)
    goal_amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    goal_description: Mapped[str | None] = mapped_column(Text, nullable=True)

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow
    )


class Complaint(Base):
    __tablename__ = "complaints"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)

    # nullable for anonymous complaints
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    text: Mapped[str] = mapped_column(Text)

    # complaint / suggestion
    complaint_type: Mapped[str] = mapped_column(String(20))

    reply_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    replied_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    replied_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow, index=True
    )

    user: Mapped[User | None] = relationship(back_populates="complaints", foreign_keys=[user_id])
    replied_by_user: Mapped[User | None] = relationship(
        back_populates="replied_complaints",
        foreign_keys=[replied_by_id],
    )


class Subject(Base):
    __tablename__ = "subjects"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


# --- Досягнення (badges) ---


class Achievement(Base):
    __tablename__ = "achievements"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    name_uk: Mapped[str] = mapped_column(String(100))
    description_uk: Mapped[str] = mapped_column(String(255))
    emoji: Mapped[str] = mapped_column(String(10), default="🏅")

    user_achievements: Mapped[list["UserAchievement"]] = relationship(
        back_populates="achievement"
    )


class UserAchievement(Base):
    __tablename__ = "user_achievements"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    achievement_id: Mapped[int] = mapped_column(
        ForeignKey("achievements.id", ondelete="CASCADE"), index=True
    )
    earned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow
    )

    user: Mapped[User] = relationship(back_populates="earned_achievements")
    achievement: Mapped[Achievement] = relationship(back_populates="user_achievements")


# --- Голосування за ціль копілки ---


class FundGoalVote(Base):
    __tablename__ = "fund_goal_votes"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    title: Mapped[str] = mapped_column(String(200))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow
    )

    options: Mapped[list["FundGoalOption"]] = relationship(
        back_populates="vote", order_by="FundGoalOption.sort_order"
    )
    choices: Mapped[list["FundGoalVoteChoice"]] = relationship(
        back_populates="vote", passive_deletes=True
    )


class FundGoalOption(Base):
    __tablename__ = "fund_goal_options"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    vote_id: Mapped[int] = mapped_column(
        ForeignKey("fund_goal_votes.id", ondelete="CASCADE"), index=True
    )
    text: Mapped[str] = mapped_column(String(255))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    vote: Mapped[FundGoalVote] = relationship(back_populates="options")
    choices: Mapped[list["FundGoalVoteChoice"]] = relationship(
        back_populates="option", passive_deletes=True
    )


class FundGoalVoteChoice(Base):
    __tablename__ = "fund_goal_vote_choices"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    vote_id: Mapped[int] = mapped_column(
        ForeignKey("fund_goal_votes.id", ondelete="CASCADE"), index=True
    )
    option_id: Mapped[int] = mapped_column(
        ForeignKey("fund_goal_options.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow
    )

    vote: Mapped[FundGoalVote] = relationship(back_populates="choices")
    option: Mapped[FundGoalOption] = relationship(back_populates="choices")


# --- Промо-тиждень (знижки в магазині) ---


class PromoPeriod(Base):
    __tablename__ = "promo_periods"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100))
    discount_percent: Mapped[float] = mapped_column(Float, default=0.0)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


# --- Перегляд для батьків (токен) ---


class ParentToken(Base):
    __tablename__ = "parent_tokens"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    token: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=datetime.utcnow
    )

    user: Mapped[User] = relationship(back_populates="parent_tokens")


# --- Шаблони причин для нарахування ---


class ReasonTemplate(Base):
    __tablename__ = "reason_templates"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    text: Mapped[str] = mapped_column(String(255))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)


