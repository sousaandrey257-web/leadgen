"""Configuration centrale du système LeadGen."""
import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)


class Config:
    # Base de données
    DATABASE_URL: str = os.getenv("DATABASE_URL", f"sqlite:///{DATA_DIR}/leadgen.db")

    # Google Places API (optionnel)
    GOOGLE_PLACES_API_KEY: str = os.getenv("GOOGLE_PLACES_API_KEY", "")

    # Claude / Anthropic API
    ANTHROPIC_API_KEY: str = os.getenv("ANTHROPIC_API_KEY", "")
    AI_MODEL: str = os.getenv("AI_MODEL", "claude-haiku-4-5-20251001")

    # Email SMTP
    SMTP_HOST: str = os.getenv("SMTP_HOST", "smtp.gmail.com")
    SMTP_PORT: int = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USER: str = os.getenv("SMTP_USER", "")
    SMTP_PASSWORD: str = os.getenv("SMTP_PASSWORD", "")
    SENDER_NAME: str = os.getenv("SENDER_NAME", "Votre Nom")
    SENDER_EMAIL: str = os.getenv("SMTP_USER", "")

    # Limitation d'envoi (conformité RGPD / anti-spam)
    MAX_EMAILS_PER_DAY: int = int(os.getenv("MAX_EMAILS_PER_DAY", "20"))
    EMAIL_DELAY_SECONDS: float = float(os.getenv("EMAIL_DELAY_SECONDS", "5.0"))

    # Application
    APP_HOST: str = os.getenv("APP_HOST", "0.0.0.0")
    APP_PORT: int = int(os.getenv("APP_PORT", "8000"))
    SECRET_KEY: str = os.getenv("SECRET_KEY", "changez-cette-cle-secrete")
    BASE_URL: str = os.getenv("BASE_URL", "http://localhost:8000")

    # Scraping (respectueux)
    REQUEST_TIMEOUT: int = int(os.getenv("REQUEST_TIMEOUT", "10"))
    REQUEST_DELAY: float = float(os.getenv("REQUEST_DELAY", "1.5"))
    USER_AGENT: str = "LeadGenBot/1.0 (contact@example.com) - respectful crawler"

    # Langue des emails générés
    EMAIL_LANGUAGE: str = os.getenv("EMAIL_LANGUAGE", "fr")


config = Config()
