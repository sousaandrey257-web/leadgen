"""
Extraction d'emails PUBLICS depuis les sites web des entreprises.
⚠️ Uniquement les emails visibles publiquement sur la page (pas de scraping caché).
Conforme RGPD : seuls les emails professionnels publics sont collectés.
"""
import logging
import re
import time
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from config import config

logger = logging.getLogger(__name__)

EMAIL_PATTERN = re.compile(
    r'\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b'
)

# Domaines à exclure (emails génériques non pertinents)
EXCLUDED_DOMAINS = {
    "example.com", "example.org", "test.com", "sentry.io",
    "wix.com", "wordpress.com", "squarespace.com",
    "google.com", "facebook.com", "twitter.com", "instagram.com",
    "apple.com", "microsoft.com", "amazon.com",
}

# Pages candidates à scraper (en plus de la page d'accueil)
CONTACT_PAGE_SLUGS = [
    "/contact", "/contact-us", "/nous-contacter", "/contacto",
    "/about", "/a-propos", "/mentions-legales",
]


def _is_valid_email(email: str, site_domain: str) -> bool:
    """Filtre les emails génériques ou hors-sujet."""
    email = email.lower()
    local, _, domain = email.partition("@")

    if domain in EXCLUDED_DOMAINS:
        return False
    if len(local) < 2 or len(domain) < 4:
        return False
    # Exclure les fichiers images/assets avec @ dans le nom
    if any(email.endswith(ext) for ext in [".png", ".jpg", ".gif", ".svg"]):
        return False

    return True


def _extract_from_html(html: str, site_domain: str) -> list[str]:
    """Extrait et filtre les emails du HTML."""
    emails = EMAIL_PATTERN.findall(html)
    seen: set[str] = set()
    result = []
    for email in emails:
        email_lower = email.lower()
        if email_lower not in seen and _is_valid_email(email_lower, site_domain):
            seen.add(email_lower)
            result.append(email_lower)
    return result


def extract_public_emails(website_url: str | None, max_pages: int = 3) -> list[str]:
    """
    Extrait les emails publics d'un site web.
    Scanne la page d'accueil + pages contact/à propos.

    Args:
        website_url: URL du site (ex: "https://monbusiness.fr")
        max_pages: Nombre max de pages à scraper

    Returns:
        Liste d'emails uniques trouvés publiquement
    """
    if not website_url:
        return []

    if not website_url.startswith(("http://", "https://")):
        website_url = "https://" + website_url

    parsed = urlparse(website_url)
    site_domain = parsed.netloc

    found_emails: set[str] = set()
    pages_to_check = [website_url]

    # Ajoute les pages contact probables
    base = f"{parsed.scheme}://{parsed.netloc}"
    for slug in CONTACT_PAGE_SLUGS[:max_pages - 1]:
        pages_to_check.append(base + slug)

    for url in pages_to_check[:max_pages]:
        try:
            resp = requests.get(
                url,
                timeout=config.REQUEST_TIMEOUT,
                headers={"User-Agent": config.USER_AGENT},
                allow_redirects=True,
            )
            if resp.status_code != 200:
                continue

            # Extraction depuis le texte brut (visible dans la source publique)
            html = resp.text[:100_000]
            emails = _extract_from_html(html, site_domain)
            found_emails.update(emails)

            time.sleep(config.REQUEST_DELAY)

        except requests.RequestException as exc:
            logger.debug("Impossible de scraper %s: %s", url, exc)
            continue

    result = sorted(found_emails)
    if result:
        logger.info("Emails publics trouvés sur %s: %s", site_domain, result)
    return result


def pick_best_email(emails: list[str], business_name: str = "") -> str | None:
    """
    Choisit le meilleur email de contact parmi une liste.
    Préfère les emails génériques pro (contact@, info@, bonjour@).
    """
    if not emails:
        return None
    if len(emails) == 1:
        return emails[0]

    priority_prefixes = ["contact", "info", "bonjour", "hello", "accueil", "pro"]
    for email in emails:
        local = email.split("@")[0]
        if any(local.startswith(p) for p in priority_prefixes):
            return email

    return emails[0]
