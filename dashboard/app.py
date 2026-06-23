"""
Dashboard web FastAPI pour LeadGen.
Routes : leads, campagnes, collecte, génération d'emails, envoi, désinscription.
"""
import csv
import io
import logging
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, Depends, FastAPI, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from config import config
from database.db import get_db_session, init_db
from database.models import Campaign, EmailLog, Lead, Unsubscribe
from utils.helpers import format_date, generate_token, score_lead

logger = logging.getLogger(__name__)

TEMPLATES_DIR = Path(__file__).parent / "templates"

app = FastAPI(title="LeadGen Dashboard", version="1.0.0")
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

# Filtres Jinja2 personnalisés
templates.env.filters["format_date"] = format_date
templates.env.filters["truncate_text"] = lambda s, n=50: (s[:n] + "…" if s and len(s) > n else s or "")


@app.on_event("startup")
def startup():
    init_db()
    from scheduler.jobs import setup_scheduler
    sched = setup_scheduler()
    sched.start()
    logger.info("LeadGen démarré — dashboard sur %s", config.BASE_URL)


# ─── Helpers ────────────────────────────────────────────────────────────────

def _get_stats(db: Session) -> dict:
    today_start = datetime.combine(date.today(), datetime.min.time())
    return {
        "total_leads": db.query(Lead).count(),
        "new_leads": db.query(Lead).filter(Lead.status == "new").count(),
        "enriched_leads": db.query(Lead).filter(Lead.status == "enriched").count(),
        "emailed_leads": db.query(Lead).filter(Lead.status == "emailed").count(),
        "emails_today": db.query(EmailLog).filter(
            EmailLog.status == "sent", EmailLog.sent_at >= today_start
        ).count(),
        "emails_limit": config.MAX_EMAILS_PER_DAY,
        "active_campaigns": db.query(Campaign).filter(Campaign.status == "active").count(),
    }


# ─── Dashboard ──────────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request, db: Session = Depends(get_db_session)):
    stats = _get_stats(db)
    recent_leads = (
        db.query(Lead)
        .order_by(Lead.created_at.desc())
        .limit(10)
        .all()
    )
    recent_logs = (
        db.query(EmailLog)
        .order_by(EmailLog.created_at.desc())
        .limit(5)
        .all()
    )
    return templates.TemplateResponse("index.html", {
        "request": request,
        "stats": stats,
        "recent_leads": recent_leads,
        "recent_logs": recent_logs,
        "page": "dashboard",
    })


# ─── Leads ──────────────────────────────────────────────────────────────────

@app.get("/leads", response_class=HTMLResponse)
def leads_list(
    request: Request,
    db: Session = Depends(get_db_session),
    status: str = "",
    category: str = "",
    city: str = "",
    search: str = "",
    page: int = 1,
):
    PAGE_SIZE = 25
    q = db.query(Lead)

    if status:
        q = q.filter(Lead.status == status)
    if category:
        q = q.filter(Lead.category == category)
    if city:
        q = q.filter(Lead.city.ilike(f"%{city}%"))
    if search:
        q = q.filter(or_(
            Lead.name.ilike(f"%{search}%"),
            Lead.email.ilike(f"%{search}%"),
        ))

    total = q.count()
    leads = q.order_by(Lead.score.desc(), Lead.created_at.desc()).offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE).all()

    # Pour les filtres déroulants
    categories = [r[0] for r in db.query(Lead.category).distinct().filter(Lead.category.isnot(None)).all()]
    statuses = ["new", "enriched", "emailed", "replied", "unsubscribed"]

    return templates.TemplateResponse("leads.html", {
        "request": request,
        "leads": leads,
        "total": total,
        "page": page,
        "page_size": PAGE_SIZE,
        "total_pages": (total + PAGE_SIZE - 1) // PAGE_SIZE,
        "categories": categories,
        "statuses": statuses,
        "filters": {"status": status, "category": category, "city": city, "search": search},
        "active_page": "leads",
    })


@app.get("/leads/export", response_class=StreamingResponse)
def export_leads_csv(db: Session = Depends(get_db_session)):
    """Export CSV de tous les leads."""
    leads = db.query(Lead).order_by(Lead.score.desc()).all()

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["ID", "Nom", "Catégorie", "Ville", "Téléphone", "Site web", "Email",
                     "Statut", "Score", "Source", "Créé le"])
    for lead in leads:
        writer.writerow([
            lead.id, lead.name, lead.category, lead.city, lead.phone,
            lead.website, lead.email, lead.status, lead.score,
            lead.source, format_date(lead.created_at),
        ])

    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=leads_export.csv"},
    )


@app.get("/leads/{lead_id}", response_class=HTMLResponse)
def lead_detail(request: Request, lead_id: int, db: Session = Depends(get_db_session)):
    lead = db.query(Lead).filter(Lead.id == lead_id).first()
    if not lead:
        raise HTTPException(status_code=404, detail="Lead introuvable")

    email_logs = (
        db.query(EmailLog)
        .filter(EmailLog.lead_id == lead_id)
        .order_by(EmailLog.created_at.desc())
        .all()
    )
    return templates.TemplateResponse("lead_detail.html", {
        "request": request,
        "lead": lead,
        "email_logs": email_logs,
        "active_page": "leads",
    })


@app.post("/leads/{lead_id}/delete")
def delete_lead(lead_id: int, db: Session = Depends(get_db_session)):
    """Suppression RGPD d'un lead (droit à l'effacement)."""
    lead = db.query(Lead).filter(Lead.id == lead_id).first()
    if not lead:
        raise HTTPException(status_code=404, detail="Lead introuvable")
    db.delete(lead)
    db.commit()
    return RedirectResponse("/leads", status_code=303)


@app.post("/leads/{lead_id}/generate-email")
def generate_email_for_lead(
    lead_id: int,
    db: Session = Depends(get_db_session),
    service: str = Form(default=""),
):
    """Génère un email de prospection via IA pour un lead spécifique."""
    from ai.email_generator import generate_prospecting_email

    lead = db.query(Lead).filter(Lead.id == lead_id).first()
    if not lead:
        raise HTTPException(status_code=404, detail="Lead introuvable")
    if not lead.unsubscribe_token:
        lead.unsubscribe_token = generate_token()
        db.commit()

    unsub_url = f"{config.BASE_URL}/unsubscribe/{lead.unsubscribe_token}"
    try:
        email_data = generate_prospecting_email(
            lead={
                "id": lead.id, "name": lead.name, "category": lead.category,
                "city": lead.city, "website": lead.website,
                "has_basic_website": lead.has_basic_website, "phone": lead.phone,
                "unsubscribe_token": lead.unsubscribe_token,
            },
            unsubscribe_url=unsub_url,
            service_offered=service or None,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Erreur IA: {exc}")

    # Sauvegarde le brouillon
    log = EmailLog(
        lead_id=lead.id,
        recipient_email=lead.email or "",
        subject=email_data["subject"],
        body=email_data["body"],
        status="pending",
    )
    db.add(log)
    db.commit()
    db.refresh(log)

    return JSONResponse({"log_id": log.id, "subject": log.subject, "body": log.body})


@app.post("/leads/{lead_id}/send-email/{log_id}")
def send_lead_email(
    lead_id: int,
    log_id: int,
    dry_run: bool = Form(default=False),
    db: Session = Depends(get_db_session),
):
    """Envoie l'email brouillon d'un lead."""
    from email_sender.sender import DailyLimitReached, UnsubscribedError, send_email

    lead = db.query(Lead).filter(Lead.id == lead_id).first()
    log = db.query(EmailLog).filter(EmailLog.id == log_id).first()
    if not lead or not log:
        raise HTTPException(status_code=404, detail="Lead ou email introuvable")

    try:
        send_email(db=db, lead=lead, subject=log.subject, body=log.body, dry_run=dry_run)
        db.commit()
        return JSONResponse({"status": "sent"})
    except DailyLimitReached as exc:
        raise HTTPException(status_code=429, detail=str(exc))
    except UnsubscribedError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


# ─── Collecte ────────────────────────────────────────────────────────────────

@app.get("/collect", response_class=HTMLResponse)
def collect_page(request: Request, db: Session = Depends(get_db_session)):
    from collectors.overpass import get_available_categories
    categories = get_available_categories()
    return templates.TemplateResponse("collect.html", {
        "request": request,
        "categories": categories,
        "active_page": "collect",
        "stats": _get_stats(db),
    })


@app.post("/collect/run")
def run_collection(
    background_tasks: BackgroundTasks,
    category: str = Form(...),
    lat: float = Form(...),
    lon: float = Form(...),
    radius_m: int = Form(default=5000),
    max_leads: int = Form(default=30),
    use_google: bool = Form(default=False),
):
    """Lance la collecte en tâche de fond."""
    from scheduler.jobs import run_full_pipeline

    def _run():
        report = run_full_pipeline(category, lat, lon, radius_m, max_leads, use_google)
        logger.info("Collecte terminée: %s", report)

    background_tasks.add_task(_run)
    return JSONResponse({"message": f"Collecte lancée pour '{category}' (rayon {radius_m}m, max {max_leads} leads). Résultats dans quelques instants."})


@app.post("/enrich/run")
def run_enrichment(background_tasks: BackgroundTasks):
    """Lance l'enrichissement des leads en attente."""
    from scheduler.jobs import enrich_pending_leads

    def _run():
        count = enrich_pending_leads(max_leads=20)
        logger.info("Enrichissement: %d leads enrichis", count)

    background_tasks.add_task(_run)
    return JSONResponse({"message": "Enrichissement lancé en arrière-plan."})


# ─── Campagnes ────────────────────────────────────────────────────────────────

@app.get("/campaigns", response_class=HTMLResponse)
def campaigns_list(request: Request, db: Session = Depends(get_db_session)):
    campaigns = db.query(Campaign).order_by(Campaign.created_at.desc()).all()

    campaign_stats = []
    for camp in campaigns:
        sent = db.query(EmailLog).filter(
            EmailLog.campaign_id == camp.id, EmailLog.status == "sent"
        ).count()
        campaign_stats.append({"campaign": camp, "sent": sent})

    return templates.TemplateResponse("campaigns.html", {
        "request": request,
        "campaign_stats": campaign_stats,
        "active_page": "campaigns",
    })


@app.post("/campaigns/create")
def create_campaign(
    name: str = Form(...),
    category_filter: str = Form(default=""),
    city_filter: str = Form(default=""),
    min_score: int = Form(default=0),
    description: str = Form(default=""),
    db: Session = Depends(get_db_session),
):
    campaign = Campaign(
        name=name,
        category_filter=category_filter or None,
        city_filter=city_filter or None,
        min_score=min_score,
        description=description or None,
        status="draft",
    )
    db.add(campaign)
    db.commit()
    db.refresh(campaign)
    return RedirectResponse(f"/campaigns/{campaign.id}", status_code=303)


@app.get("/campaigns/{campaign_id}", response_class=HTMLResponse)
def campaign_detail(request: Request, campaign_id: int, db: Session = Depends(get_db_session)):
    campaign = db.query(Campaign).filter(Campaign.id == campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campagne introuvable")

    # Leads éligibles (avec email, non désinscrit, score suffisant)
    q = db.query(Lead).filter(
        Lead.email.isnot(None),
        Lead.status.in_(["enriched", "new"]),
        Lead.score >= campaign.min_score,
    )
    if campaign.category_filter:
        q = q.filter(Lead.category == campaign.category_filter)
    if campaign.city_filter:
        q = q.filter(Lead.city.ilike(f"%{campaign.city_filter}%"))

    eligible_leads = q.order_by(Lead.score.desc()).all()

    logs = (
        db.query(EmailLog)
        .filter(EmailLog.campaign_id == campaign_id)
        .order_by(EmailLog.created_at.desc())
        .all()
    )
    sent_count = sum(1 for l in logs if l.status == "sent")

    return templates.TemplateResponse("campaign_detail.html", {
        "request": request,
        "campaign": campaign,
        "eligible_leads": eligible_leads,
        "logs": logs,
        "sent_count": sent_count,
        "active_page": "campaigns",
        "max_emails_per_day": config.MAX_EMAILS_PER_DAY,
    })


@app.post("/campaigns/{campaign_id}/activate")
def activate_campaign(campaign_id: int, db: Session = Depends(get_db_session)):
    campaign = db.query(Campaign).filter(Campaign.id == campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campagne introuvable")
    campaign.status = "active"
    db.commit()
    return RedirectResponse(f"/campaigns/{campaign_id}", status_code=303)


@app.post("/campaigns/{campaign_id}/send")
def send_campaign_now(
    campaign_id: int,
    background_tasks: BackgroundTasks,
    dry_run: bool = Form(default=False),
    service: str = Form(default=""),
    db: Session = Depends(get_db_session),
):
    """Génère + envoie les emails pour tous les leads éligibles de la campagne."""
    from ai.email_generator import generate_prospecting_email
    from email_sender.sender import (DailyLimitReached, UnsubscribedError,
                                     send_email)

    campaign = db.query(Campaign).filter(Campaign.id == campaign_id).first()
    if not campaign:
        raise HTTPException(status_code=404, detail="Campagne introuvable")

    q = db.query(Lead).filter(
        Lead.email.isnot(None),
        Lead.status.in_(["enriched", "new"]),
        Lead.score >= campaign.min_score,
    )
    if campaign.category_filter:
        q = q.filter(Lead.category == campaign.category_filter)
    if campaign.city_filter:
        q = q.filter(Lead.city.ilike(f"%{campaign.city_filter}%"))

    leads = q.order_by(Lead.score.desc()).limit(config.MAX_EMAILS_PER_DAY).all()

    if not leads:
        return JSONResponse({"message": "Aucun lead éligible trouvé.", "sent": 0})

    def _run_send():
        from database.db import SessionLocal
        import time

        session = SessionLocal()
        try:
            sent = 0
            for lead in leads:
                if not lead.unsubscribe_token:
                    lead.unsubscribe_token = generate_token()
                    session.merge(lead)

                unsub_url = f"{config.BASE_URL}/unsubscribe/{lead.unsubscribe_token}"
                try:
                    email_data = generate_prospecting_email(
                        lead={
                            "id": lead.id, "name": lead.name, "category": lead.category,
                            "city": lead.city, "website": lead.website,
                            "has_basic_website": lead.has_basic_website, "phone": lead.phone,
                        },
                        unsubscribe_url=unsub_url,
                        service_offered=service or None,
                    )
                    db_lead = session.query(Lead).get(lead.id)
                    send_email(
                        db=session,
                        lead=db_lead,
                        subject=email_data["subject"],
                        body=email_data["body"],
                        campaign_id=campaign_id,
                        dry_run=dry_run,
                    )
                    session.commit()
                    sent += 1
                    time.sleep(config.EMAIL_DELAY_SECONDS)
                except DailyLimitReached:
                    logger.warning("Limite atteinte, arrêt campagne")
                    break
                except Exception as exc:
                    logger.error("Erreur lead %d: %s", lead.id, exc)
                    session.rollback()
            logger.info("Campagne %d: %d emails envoyés", campaign_id, sent)
        finally:
            session.close()

    background_tasks.add_task(_run_send)
    mode = "simulation" if dry_run else "envoi réel"
    return JSONResponse({"message": f"Campagne lancée ({mode}) pour {len(leads)} leads."})


# ─── Désinscription (RGPD) ───────────────────────────────────────────────────

@app.get("/unsubscribe/{token}", response_class=HTMLResponse)
def unsubscribe_page(request: Request, token: str, db: Session = Depends(get_db_session)):
    lead = db.query(Lead).filter(Lead.unsubscribe_token == token).first()
    return templates.TemplateResponse("unsubscribe.html", {
        "request": request,
        "lead": lead,
        "token": token,
        "confirmed": False,
    })


@app.post("/unsubscribe/{token}")
def unsubscribe_confirm(
    token: str,
    request: Request,
    db: Session = Depends(get_db_session),
):
    from email_sender.sender import add_unsubscribe

    lead = db.query(Lead).filter(Lead.unsubscribe_token == token).first()
    if lead and lead.email:
        add_unsubscribe(db, lead.email, token, reason="user_request")
    return templates.TemplateResponse("unsubscribe.html", {
        "request": request,
        "lead": lead,
        "token": token,
        "confirmed": True,
    })


# ─── API JSON ────────────────────────────────────────────────────────────────

@app.get("/api/stats")
def api_stats(db: Session = Depends(get_db_session)):
    return _get_stats(db)


@app.get("/api/leads")
def api_leads(
    db: Session = Depends(get_db_session),
    status: str = "",
    limit: int = Query(default=50, le=200),
):
    q = db.query(Lead)
    if status:
        q = q.filter(Lead.status == status)
    leads = q.order_by(Lead.score.desc()).limit(limit).all()
    return [
        {
            "id": l.id, "name": l.name, "category": l.category, "city": l.city,
            "email": l.email, "website": l.website, "status": l.status, "score": l.score,
        }
        for l in leads
    ]
