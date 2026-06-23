"""
LeadGen — Système de génération de leads pour PME locales.
Point d'entrée principal : démarre le serveur FastAPI + scheduler APScheduler.

Usage:
    python main.py                    # Démarrage complet
    python main.py --cli enrich       # Enrichir les leads en attente (CLI)
    python main.py --cli collect --category restaurant --city Paris --radius 5000
"""
import argparse
import logging
import sys

import uvicorn

from config import config
from utils.helpers import setup_logging


def run_server():
    """Démarre le serveur web FastAPI."""
    from dashboard.app import app
    uvicorn.run(
        app,
        host=config.APP_HOST,
        port=config.APP_PORT,
        log_level="info",
    )


def cli_enrich(args):
    """CLI : enrichit les leads en attente."""
    from database.db import init_db
    from scheduler.jobs import enrich_pending_leads

    init_db()
    max_leads = getattr(args, "max", 20)
    count = enrich_pending_leads(max_leads=max_leads)
    print(f"✓ {count} leads enrichis.")


def cli_collect(args):
    """CLI : collecte de leads pour une catégorie et ville."""
    from database.db import init_db
    from scheduler.jobs import run_full_pipeline

    init_db()

    # Coordonnées par défaut si non fournies
    lat = getattr(args, "lat", None)
    lon = getattr(args, "lon", None)

    if not lat or not lon:
        # Coordonnées de Paris par défaut
        print("⚠ Coordonnées non fournies, utilisation de Paris par défaut.")
        lat, lon = 48.8566, 2.3522

    report = run_full_pipeline(
        category=args.category,
        lat=float(lat),
        lon=float(lon),
        radius_m=getattr(args, "radius", 5000),
        max_leads=getattr(args, "max", 30),
        use_google=getattr(args, "google", False),
    )
    print(f"✓ Collecte terminée : {report['collected']} trouvés, {report['new']} nouveaux, {report['enriched']} enrichis.")
    if report["errors"]:
        for err in report["errors"]:
            print(f"  ✗ {err}")


def cli_stats(args):
    """CLI : affiche les statistiques de la base."""
    from database.db import SessionLocal, init_db
    from database.models import EmailLog, Lead

    init_db()
    db = SessionLocal()
    total = db.query(Lead).count()
    by_status = {}
    for status in ["new", "enriched", "emailed", "replied", "unsubscribed"]:
        by_status[status] = db.query(Lead).filter(Lead.status == status).count()
    sent_emails = db.query(EmailLog).filter(EmailLog.status == "sent").count()
    db.close()

    print(f"\n{'─' * 40}")
    print(f"  LEADGEN — Statistiques")
    print(f"{'─' * 40}")
    print(f"  Total leads       : {total}")
    for status, count in by_status.items():
        print(f"  {status:<18}: {count}")
    print(f"  Emails envoyés    : {sent_emails}")
    print(f"{'─' * 40}\n")


def main():
    setup_logging()
    parser = argparse.ArgumentParser(description="LeadGen — Système de prospection B2B local")
    parser.add_argument("--cli", choices=["enrich", "collect", "stats"], help="Mode CLI (sans serveur web)")
    parser.add_argument("--category", default="restaurant", help="Catégorie pour la collecte")
    parser.add_argument("--lat", type=float, help="Latitude du centre de recherche")
    parser.add_argument("--lon", type=float, help="Longitude du centre de recherche")
    parser.add_argument("--radius", type=int, default=5000, help="Rayon en mètres (défaut: 5000)")
    parser.add_argument("--max", type=int, default=30, help="Nombre max de leads (défaut: 30)")
    parser.add_argument("--google", action="store_true", help="Utiliser Google Places au lieu d'Overpass")

    args = parser.parse_args()

    if args.cli == "enrich":
        cli_enrich(args)
    elif args.cli == "collect":
        cli_collect(args)
    elif args.cli == "stats":
        cli_stats(args)
    else:
        print(f"""
╔══════════════════════════════════════════╗
║  LeadGen — Système de génération leads   ║
║  Dashboard → {config.BASE_URL:<27}  ║
╚══════════════════════════════════════════╝
        """)
        run_server()


if __name__ == "__main__":
    main()
