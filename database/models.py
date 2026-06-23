"""Modèles SQLAlchemy pour la base de données LeadGen."""
from datetime import datetime
from typing import List, Optional
from sqlalchemy import (
    Boolean, DateTime, ForeignKey, Integer, String, Text, func
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Lead(Base):
    __tablename__ = "leads"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    address: Mapped[Optional[str]] = mapped_column(String(500))
    city: Mapped[Optional[str]] = mapped_column(String(100))
    country: Mapped[str] = mapped_column(String(50), default="France")
    category: Mapped[Optional[str]] = mapped_column(String(100))
    phone: Mapped[Optional[str]] = mapped_column(String(50))
    website: Mapped[Optional[str]] = mapped_column(String(500))
    email: Mapped[Optional[str]] = mapped_column(String(255))
    source: Mapped[Optional[str]] = mapped_column(String(100))   # google_places | overpass | manual
    place_id: Mapped[Optional[str]] = mapped_column(String(255), unique=True)
    latitude: Mapped[Optional[float]] = mapped_column()
    longitude: Mapped[Optional[float]] = mapped_column()

    # Statut du lead
    status: Mapped[str] = mapped_column(
        String(50), default="new"
    )  # new | enriched | emailed | replied | unsubscribed

    # Enrichissement
    website_status: Mapped[Optional[str]] = mapped_column(String(50))  # online | offline | none
    has_basic_website: Mapped[Optional[bool]] = mapped_column(Boolean)  # site simple/basique → priorité
    score: Mapped[int] = mapped_column(Integer, default=0)  # 0–10
    notes: Mapped[Optional[str]] = mapped_column(Text)
    unsubscribe_token: Mapped[Optional[str]] = mapped_column(String(64), unique=True)

    # Horodatages
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=func.now(), onupdate=func.now())
    last_contacted: Mapped[Optional[datetime]] = mapped_column(DateTime)
    enriched_at: Mapped[Optional[datetime]] = mapped_column(DateTime)

    # Relations
    email_logs: Mapped[List["EmailLog"]] = relationship(
        "EmailLog", back_populates="lead", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Lead id={self.id} name={self.name!r} status={self.status!r}>"


class Campaign(Base):
    __tablename__ = "campaigns"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(String(50), default="draft")  # draft | active | paused | completed
    category_filter: Mapped[Optional[str]] = mapped_column(String(100))
    city_filter: Mapped[Optional[str]] = mapped_column(String(100))
    min_score: Mapped[int] = mapped_column(Integer, default=0)
    description: Mapped[Optional[str]] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=func.now(), onupdate=func.now())

    email_logs: Mapped[List["EmailLog"]] = relationship(
        "EmailLog", back_populates="campaign", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Campaign id={self.id} name={self.name!r} status={self.status!r}>"


class EmailLog(Base):
    __tablename__ = "email_logs"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"))
    campaign_id: Mapped[Optional[int]] = mapped_column(ForeignKey("campaigns.id", ondelete="SET NULL"))

    recipient_email: Mapped[str] = mapped_column(String(255))
    subject: Mapped[str] = mapped_column(String(500))
    body: Mapped[str] = mapped_column(Text)

    status: Mapped[str] = mapped_column(String(50), default="pending")  # pending | sent | failed
    error_message: Mapped[Optional[str]] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())
    sent_at: Mapped[Optional[datetime]] = mapped_column(DateTime)

    lead: Mapped["Lead"] = relationship("Lead", back_populates="email_logs")
    campaign: Mapped[Optional["Campaign"]] = relationship("Campaign", back_populates="email_logs")

    def __repr__(self) -> str:
        return f"<EmailLog id={self.id} lead_id={self.lead_id} status={self.status!r}>"


class Unsubscribe(Base):
    """Liste de désinscription RGPD."""
    __tablename__ = "unsubscribes"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    token: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    reason: Mapped[Optional[str]] = mapped_column(String(255))
    unsubscribed_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())

    def __repr__(self) -> str:
        return f"<Unsubscribe email={self.email!r}>"
