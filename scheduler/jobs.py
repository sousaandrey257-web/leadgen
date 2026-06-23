"""
Pipeline automatique : collecte → enrichissement → génération emails → envoi.
Utilise APScheduler pour planifier les tâches.
"""
import logging
from datetime import datetime, timezone

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy.orm import Session

from config import config
from database.db import SessionLocal
from database.models import Lead
from enrichment.email_extractor import extract_public_emails, pick_best_email
from enrichment.web_checker import check_website
from utils.helpers import generate_token, score_lead

logger = logging.getLogger(__name__)

scheduler = BackgroundScheduler(timezone="Europe/Paris")


# ─── Tâches individuelles ────────────────────────────────────────────────────

def enrich_pending_leads(max_leads: int = 10) -> int:
    """
    Enrichit les leads en statut 'new' : vérifie site web + extrait emails publics.
    Retourne le nombre de leads enrichis.
    """
    db: Session = SessionLocal()
    try:
        leads = (
            db.query(Lead)
            .filter(Lead.status == "new")
            .order_by(Lead.created_at.asc())
            .limit(max_leads)
            .all()
        )

        enriched_count = 0
        for lead in leads:
            try:
                # Vérification site web
                web_result = check_website(lead.website)
                lead.website_status = web_result["status"]
                lead.has_basic_website = web_result.get("has_basic_website")

                # Extraction email public (si pas déjà renseigné)
                if not lead.email and lead.website:
                    emails = extract_public_emails(lead.website)
                    best = pick_best_email(emails, lead.name)
                    if best:
                        lead.email = best

                # Génération token désinscription unique
                if not lead.unsubscribe_token:
                    lead.unsubscribe_token = generate_token()

                # Scoring
                lead.score = score_lead({
                    "website": lead.website,
                    "has_basic_website": lead.has_basic_website,
                    "email": lead.email,
                    "phone": lead.phone,
                    "category": lead.category,
                    "city": lead.city,
                })

                lead.status = "enriched"
                lead.enriched_at = datetime.now(timezone.utc)
                db.commit()
                enriched_count += 1
                logger.info("Lead enrichi: %s (score: %d)", lead.name, lead.score)

            except Exception as exc:
                logger.error("Erreur enrichissement lead %d (%s): %s", lead.id, lead.name, exc)
                db.rollback()

        return enriched_count

    finally:
        db.close()


def run_full_pipeline(
    category: str,
    lat: float,
    lon: float,
    radius_m: int = 5000,
    max_leads: int = 30,
    use_google: bool = False,
) -> dict:
    """
    Pipeline complet :
    1. Collecte de leads (Overpass ou Google Places)
    2. Sauvegarde en base
    3. Enrichissement

    Returns: rapport d'exécution
    """
    from collectors import google_places, overpass
    from database.db import get_db

    report = {"collected": 0, "new": 0, "enriched": 0, "errors": []}

    # Étape 1 : Collecte
    try:
        if use_google and config.GOOGLE_PLACES_API_KEY:
            businesses = google_places.search_businesses(category, lat, lon, radius_m, max_leads)
        else:
            businesses = overpass.search_businesses(category, lat, lon, radius_m, max_leads)
        report["collected"] = len(businesses)
    except Exception as exc:
        report["errors"].append(f"Collecte: {exc}")
        return report

    # Étape 2 : Sauvegarde
    db: Session = SessionLocal()
    try:
        for biz in businesses:
            # Évite les doublons via place_id
            if biz.get("place_id"):
                existing = db.query(Lead).filter(Lead.place_id == biz["place_id"]).first()
                if existing:
                    continue

            lead = Lead(
                name=biz["name"],
                address=biz.get("address"),
                city=biz.get("city"),
                category=biz.get("category"),
                phone=biz.get("phone"),
                website=biz.get("website"),
                email=biz.get("email"),
                source=biz.get("source", "overpass"),
                place_id=biz.get("place_id"),
                latitude=biz.get("latitude"),
                longitude=biz.get("longitude"),
                unsubscribe_token=generate_token(),
            )
            db.add(lead)
            report["new"] += 1

        db.commit()
    except Exception as exc:
        db.rollback()
        report["errors"].append(f"Sauvegarde: {exc}")
    finally:
        db.close()

    # Étape 3 : Enrichissement
    report["enriched"] = enrich_pending_leads(max_leads=report["new"])

    logger.info("Pipeline terminé: %s", report)
    return report


# ─── Configuration des jobs récurrents ───────────────────────────────────────

def setup_scheduler() -> BackgroundScheduler:
    """Configure et retourne le scheduler APScheduler."""

    # Enrichissement automatique toutes les heures (si des leads 'new' existent)
    scheduler.add_job(
        enrich_pending_leads,
        trigger=CronTrigger(minute=0),  # Toutes les heures pile
        id="enrich_leads",
        name="Enrichissement automatique des leads",
        replace_existing=True,
        kwargs={"max_leads": 20},
    )

    logger.info("Scheduler configuré (enrichissement toutes les heures)")
    return scheduler
