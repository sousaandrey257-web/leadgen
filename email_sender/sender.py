"""
Module d'envoi d'emails SMTP avec rate limiting strict.
Conforme anti-spam : max 20-50 emails/jour, délai entre envois, gestion unsubscribe.
"""
import logging
import smtplib
import time
from datetime import date, datetime, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any

from sqlalchemy.orm import Session

from config import config
from database.models import EmailLog, Lead, Unsubscribe

logger = logging.getLogger(__name__)


class DailyLimitReached(Exception):
    """Levée quand la limite journalière d'envoi est atteinte."""


class UnsubscribedError(Exception):
    """Levée si le destinataire est désinscrit."""


def _count_sent_today(db: Session) -> int:
    """Compte les emails envoyés aujourd'hui (UTC)."""
    today_start = datetime.combine(date.today(), datetime.min.time())
    return (
        db.query(EmailLog)
        .filter(EmailLog.status == "sent", EmailLog.sent_at >= today_start)
        .count()
    )


def _is_unsubscribed(db: Session, email: str) -> bool:
    return db.query(Unsubscribe).filter(Unsubscribe.email == email.lower()).first() is not None


def _build_mime_message(
    recipient_email: str,
    recipient_name: str,
    subject: str,
    body_text: str,
) -> MIMEMultipart:
    """Construit le message MIME avec en-têtes conformes."""
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = f"{config.SENDER_NAME} <{config.SENDER_EMAIL}>"
    msg["To"] = recipient_email
    msg["Reply-To"] = config.SENDER_EMAIL
    msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"

    # Corps texte brut (obligatoire pour conformité anti-spam)
    text_part = MIMEText(body_text, "plain", "utf-8")
    msg.attach(text_part)

    # Corps HTML (version mise en forme)
    html_body = body_text.replace("\n", "<br>")
    html_content = f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"></head>
<body style="font-family:Arial,sans-serif;max-width:600px;margin:0 auto;padding:20px;color:#333;">
{html_body}
</body>
</html>"""
    html_part = MIMEText(html_content, "html", "utf-8")
    msg.attach(html_part)

    return msg


def send_email(
    db: Session,
    lead: Lead,
    subject: str,
    body: str,
    campaign_id: int | None = None,
    dry_run: bool = False,
) -> EmailLog:
    """
    Envoie un email à un lead en respectant les contraintes RGPD/anti-spam.

    Args:
        db: Session SQLAlchemy
        lead: Lead destinataire
        subject: Sujet de l'email
        body: Corps de l'email (texte brut)
        campaign_id: ID de campagne (optionnel)
        dry_run: Si True, simule l'envoi sans SMTP réel

    Returns:
        EmailLog créé

    Raises:
        DailyLimitReached: limite journalière atteinte
        UnsubscribedError: destinataire désinscrit
        ValueError: email manquant
    """
    if not lead.email:
        raise ValueError(f"Lead {lead.id} ({lead.name}) n'a pas d'email.")

    recipient = lead.email.lower().strip()

    # Vérification désinscription
    if _is_unsubscribed(db, recipient):
        raise UnsubscribedError(f"{recipient} est désinscrit.")

    # Vérification limite journalière
    sent_today = _count_sent_today(db)
    if sent_today >= config.MAX_EMAILS_PER_DAY:
        raise DailyLimitReached(
            f"Limite journalière atteinte : {sent_today}/{config.MAX_EMAILS_PER_DAY} emails envoyés."
        )

    # Création du log en base AVANT envoi
    log = EmailLog(
        lead_id=lead.id,
        campaign_id=campaign_id,
        recipient_email=recipient,
        subject=subject,
        body=body,
        status="pending",
    )
    db.add(log)
    db.flush()

    if dry_run:
        logger.info("[DRY RUN] Email simulé pour %s <%s> (sujet: %s)", lead.name, recipient, subject)
        log.status = "sent"
        log.sent_at = datetime.now(timezone.utc)
        lead.status = "emailed"
        lead.last_contacted = datetime.now(timezone.utc)
        return log

    # Envoi SMTP réel
    try:
        msg = _build_mime_message(recipient, lead.name, subject, body)

        with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=30) as server:
            server.ehlo()
            server.starttls()
            server.login(config.SMTP_USER, config.SMTP_PASSWORD)
            server.sendmail(config.SENDER_EMAIL, [recipient], msg.as_string())

        log.status = "sent"
        log.sent_at = datetime.now(timezone.utc)
        lead.status = "emailed"
        lead.last_contacted = datetime.now(timezone.utc)

        logger.info("Email envoyé à %s <%s> (%d/%d aujourd'hui)",
                    lead.name, recipient, sent_today + 1, config.MAX_EMAILS_PER_DAY)

    except smtplib.SMTPException as exc:
        log.status = "failed"
        log.error_message = str(exc)
        logger.error("Échec SMTP pour %s <%s>: %s", lead.name, recipient, exc)
        raise

    return log


def send_campaign(
    db: Session,
    leads: list[Lead],
    email_data: list[dict[str, str]],
    campaign_id: int | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """
    Envoie une campagne d'emails avec rate limiting entre chaque envoi.

    Args:
        leads: Liste de leads (avec email renseigné)
        email_data: Liste de dicts {"subject": ..., "body": ...} (même ordre que leads)
        campaign_id: ID de campagne
        dry_run: Mode simulation

    Returns:
        Rapport avec sent, skipped, failed
    """
    report = {"sent": 0, "skipped": 0, "failed": 0, "errors": []}

    for lead, data in zip(leads, email_data):
        if not lead.email:
            report["skipped"] += 1
            continue

        try:
            send_email(
                db=db,
                lead=lead,
                subject=data["subject"],
                body=data["body"],
                campaign_id=campaign_id,
                dry_run=dry_run,
            )
            db.commit()
            report["sent"] += 1

            # Délai anti-spam entre chaque envoi
            time.sleep(config.EMAIL_DELAY_SECONDS)

        except DailyLimitReached as exc:
            logger.warning("Limite atteinte, arrêt de la campagne: %s", exc)
            report["errors"].append(str(exc))
            db.commit()
            break

        except UnsubscribedError:
            report["skipped"] += 1
            db.commit()

        except Exception as exc:
            report["failed"] += 1
            report["errors"].append(f"Lead {lead.id}: {exc}")
            db.rollback()

    return report


def add_unsubscribe(db: Session, email: str, token: str, reason: str | None = None) -> Unsubscribe:
    """Ajoute une adresse email à la liste de désinscription."""
    existing = db.query(Unsubscribe).filter(Unsubscribe.email == email.lower()).first()
    if existing:
        return existing

    unsub = Unsubscribe(email=email.lower(), token=token, reason=reason)
    db.add(unsub)

    # Met à jour le statut du lead correspondant
    lead = db.query(Lead).filter(Lead.email == email.lower()).first()
    if lead:
        lead.status = "unsubscribed"

    db.commit()
    logger.info("Désinscription enregistrée pour %s", email)
    return unsub
