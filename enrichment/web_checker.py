"""
Vérification de site web : statut, modernité, présence de marketing.
Respecte robots.txt et les délais entre requêtes.
"""
import logging
import re
import time
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

from config import config

logger = logging.getLogger(__name__)

# Indicateurs d'un site moderne / avec marketing
MODERN_INDICATORS = [
    "google-analytics", "gtag", "pixel", "hotjar", "hubspot",
    "mailchimp", "sendinblue", "klaviyo", "intercom",
    "react", "vue", "angular", "next.js", "gatsby",
    "bootstrap", "tailwind",
]

# Indicateurs d'un site basique / sans marketing (priorité haute)
BASIC_INDICATORS = [
    "wix.com", "weebly.com", "jimdo.com",
    "site123.com", "webnode", "wordpress.com",
]


def _can_crawl(url: str) -> bool:
    """Vérifie robots.txt avant de scraper."""
    try:
        parsed = urlparse(url)
        robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
        rp = RobotFileParser()
        rp.set_url(robots_url)
        rp.read()
        return rp.can_fetch(config.USER_AGENT, url)
    except Exception:
        return True  # Par défaut, on autorise si robots.txt inaccessible


def _normalize_url(url: str) -> str:
    if not url:
        return ""
    url = url.strip()
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    return url


def check_website(url: str | None) -> dict:
    """
    Vérifie un site web et retourne ses caractéristiques.

    Returns:
        dict avec: status, is_reachable, has_basic_website, response_time_ms
    """
    if not url:
        return {"status": "none", "is_reachable": False, "has_basic_website": None, "response_time_ms": None}

    url = _normalize_url(url)

    # Vérification robots.txt
    if not _can_crawl(url):
        logger.info("robots.txt interdit le crawl de %s", url)
        return {"status": "robots_blocked", "is_reachable": True, "has_basic_website": None, "response_time_ms": None}

    try:
        start = time.time()
        resp = requests.get(
            url,
            timeout=config.REQUEST_TIMEOUT,
            headers={"User-Agent": config.USER_AGENT},
            allow_redirects=True,
            stream=False,
        )
        elapsed_ms = int((time.time() - start) * 1000)

        if resp.status_code >= 400:
            return {"status": "error", "is_reachable": False, "has_basic_website": None, "response_time_ms": elapsed_ms}

        html = resp.text[:50_000]  # On ne lit que les 50 premiers Ko
        soup = BeautifulSoup(html, "lxml")
        text_lower = html.lower()

        # Détection site basique / sans tracking marketing
        is_basic = any(ind in text_lower for ind in BASIC_INDICATORS)
        has_modern = any(ind in text_lower for ind in MODERN_INDICATORS)

        # Site "sans marketing" = priorité → lead chaud
        has_basic_website = is_basic or not has_modern

        time.sleep(config.REQUEST_DELAY)
        return {
            "status": "online",
            "is_reachable": True,
            "has_basic_website": has_basic_website,
            "response_time_ms": elapsed_ms,
            "title": (soup.title.string.strip() if soup.title and soup.title.string else None),
        }

    except requests.Timeout:
        return {"status": "timeout", "is_reachable": False, "has_basic_website": None, "response_time_ms": None}
    except requests.RequestException as exc:
        logger.debug("Impossible de vérifier %s: %s", url, exc)
        return {"status": "offline", "is_reachable": False, "has_basic_website": None, "response_time_ms": None}
