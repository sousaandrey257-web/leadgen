"""Fonctions utilitaires partagées."""
import hashlib
import logging
import secrets
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


def generate_token(length: int = 32) -> str:
    """Génère un token URL-safe sécurisé pour les liens de désinscription."""
    return secrets.token_urlsafe(length)


def score_lead(lead_data: dict) -> int:
    """
    Calcule un score de priorité de 0 à 10 pour un lead.
    Score élevé = lead plus susceptible d'avoir besoin de nos services.
    """
    score = 0

    # A un site web → il a conscience du web (+1)
    if lead_data.get("website"):
        score += 1

    # Site web basique / sans marketing → besoin d'aide (+3)
    if lead_data.get("has_basic_website"):
        score += 3

    # Email public disponible → contact direct possible (+2)
    if lead_data.get("email"):
        score += 2

    # Numéro de téléphone → entreprise active (+1)
    if lead_data.get("phone"):
        score += 1

    # Catégories haute valeur perçue (+1)
    high_value_cats = {"restaurant", "hotel", "spa", "salle_sport", "coiffeur", "médecin", "dentiste"}
    if lead_data.get("category") in high_value_cats:
        score += 1

    # Ville renseignée → lead localisé (+1)
    if lead_data.get("city"):
        score += 1

    # Pas de site du tout → opportunité maximale (+1, car on peut leur en créer un)
    if not lead_data.get("website"):
        score += 1

    return min(score, 10)


def format_date(dt: datetime | None) -> str:
    """Formate une date pour affichage."""
    if not dt:
        return "—"
    return dt.strftime("%d/%m/%Y %H:%M")


def truncate(text: str, max_len: int = 60) -> str:
    if not text:
        return ""
    return text[:max_len] + "…" if len(text) > max_len else text


def setup_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
