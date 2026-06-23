"""
Génération d'emails de prospection personnalisés via Claude API.
Emails courts, professionnels, non-agressifs, conformes RGPD.
"""
import logging
from typing import Any

import anthropic

from config import config

logger = logging.getLogger(__name__)

SYSTEM_PROMPT_FR = """Tu es un expert en prospection commerciale B2B pour des petites entreprises locales.
Tu rédiges des emails de prospection professionnels, chaleureux et non-agressifs.

Tes emails respectent ces règles absolues :
- Maximum 120 mots (corps de l'email, hors sujet et signature)
- Ton naturel et humain, jamais vendeur ou agressif
- Une seule proposition de valeur claire
- Un seul appel à l'action simple (répondre ou appel de 15 min)
- Toujours inclure le lien de désinscription fourni
- Ne jamais promettre de résultats garantis
- Ne jamais utiliser de majuscules excessives ou d'exclamations
- Écrire en français professionnel mais accessible"""

SYSTEM_PROMPT_EN = """You are a B2B outreach expert for local small businesses.
You write professional, warm, non-aggressive prospecting emails.

Strict rules:
- Maximum 120 words (body only, excluding subject and signature)
- Natural and human tone, never salesy or aggressive
- One clear value proposition
- One simple call to action (reply or 15-min call)
- Always include the unsubscribe link provided
- Never promise guaranteed results
- Write in professional but accessible English"""

USER_PROMPT_TEMPLATE = """Génère un email de prospection pour cette entreprise :

Nom : {name}
Catégorie : {category}
Ville : {city}
Site web : {website_info}
Téléphone disponible : {has_phone}

Notre service proposé : {service_offered}
Lien de désinscription : {unsubscribe_url}
Nom de l'expéditeur : {sender_name}

Format de réponse (respecte exactement ce format) :
Objet: [ton sujet ici]
---
[Corps de l'email ici]

[Signature avec {sender_name}]

P.S. Pour ne plus recevoir nos messages : {unsubscribe_url}"""

USER_PROMPT_TEMPLATE_EN = """Generate a prospecting email for this business:

Name: {name}
Category: {category}
City: {city}
Website: {website_info}
Phone available: {has_phone}

Our offered service: {service_offered}
Unsubscribe link: {unsubscribe_url}
Sender name: {sender_name}

Response format (strictly follow this format):
Subject: [your subject here]
---
[Email body here]

[Signature with {sender_name}]

P.S. To unsubscribe: {unsubscribe_url}"""

DEFAULT_SERVICE_FR = "aide à améliorer leur visibilité en ligne et attirer plus de clients locaux"
DEFAULT_SERVICE_EN = "help improve their online visibility and attract more local customers"


def generate_prospecting_email(
    lead: dict[str, Any],
    unsubscribe_url: str,
    service_offered: str | None = None,
    language: str | None = None,
) -> dict[str, str]:
    """
    Génère un email de prospection personnalisé via Claude.

    Args:
        lead: Dict avec name, category, city, website, phone, email
        unsubscribe_url: URL de désinscription unique pour ce lead
        service_offered: Description du service proposé (optionnel)
        language: "fr" ou "en" (défaut: config.EMAIL_LANGUAGE)

    Returns:
        dict avec "subject" et "body"
    """
    if not config.ANTHROPIC_API_KEY:
        raise ValueError("ANTHROPIC_API_KEY non configurée.")

    lang = language or config.EMAIL_LANGUAGE
    is_fr = lang == "fr"

    service = service_offered or (DEFAULT_SERVICE_FR if is_fr else DEFAULT_SERVICE_EN)
    system_prompt = SYSTEM_PROMPT_FR if is_fr else SYSTEM_PROMPT_EN
    template = USER_PROMPT_TEMPLATE if is_fr else USER_PROMPT_TEMPLATE_EN

    # Informations sur le site web
    website = lead.get("website")
    if not website:
        website_info = "aucun site web détecté" if is_fr else "no website detected"
    elif lead.get("has_basic_website"):
        website_info = f"{website} (site basique)" if is_fr else f"{website} (basic website)"
    else:
        website_info = website

    user_prompt = template.format(
        name=lead.get("name", ""),
        category=lead.get("category", "entreprise locale"),
        city=lead.get("city", "votre ville"),
        website_info=website_info,
        has_phone="oui" if lead.get("phone") else "non",
        service_offered=service,
        unsubscribe_url=unsubscribe_url,
        sender_name=config.SENDER_NAME,
    )

    client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)

    try:
        message = client.messages.create(
            model=config.AI_MODEL,
            max_tokens=600,
            system=system_prompt,
            messages=[{"role": "user", "content": user_prompt}],
        )
        raw = message.content[0].text.strip()
    except anthropic.APIError as exc:
        logger.error("Erreur Claude API: %s", exc)
        raise

    return _parse_email_response(raw)


def _parse_email_response(raw: str) -> dict[str, str]:
    """Extrait le sujet et le corps depuis la réponse formatée de Claude."""
    lines = raw.strip().splitlines()
    subject = ""
    body_lines = []
    in_body = False

    for line in lines:
        stripped = line.strip()
        if not in_body:
            if stripped.startswith("Objet:") or stripped.startswith("Subject:"):
                subject = stripped.split(":", 1)[1].strip()
            elif stripped == "---":
                in_body = True
        else:
            body_lines.append(line)

    # Fallback si le format n'est pas respecté
    if not subject:
        subject = lines[0].replace("Objet:", "").replace("Subject:", "").strip()
        body_lines = lines[1:]

    body = "\n".join(body_lines).strip()
    return {"subject": subject, "body": body}


def generate_batch(
    leads: list[dict[str, Any]],
    unsubscribe_base_url: str,
    service_offered: str | None = None,
) -> list[dict[str, str]]:
    """Génère des emails pour une liste de leads (un par un, avec gestion d'erreurs)."""
    results = []
    for lead in leads:
        token = lead.get("unsubscribe_token", "")
        unsub_url = f"{unsubscribe_base_url}/unsubscribe/{token}"
        try:
            email_data = generate_prospecting_email(lead, unsub_url, service_offered)
            results.append({"lead_id": lead["id"], "success": True, **email_data})
        except Exception as exc:
            logger.error("Génération échouée pour lead %s: %s", lead.get("id"), exc)
            results.append({"lead_id": lead["id"], "success": False, "subject": "", "body": str(exc)})
    return results
