"""
Collecteur via Google Places API (Legacy Nearby Search).
Nécessite une clé API : https://developers.google.com/maps/documentation/places/web-service
Quota gratuit : 1000 req/mois (au-delà facturation Google)
"""
import logging
import time
from typing import Any

import requests

from config import config

logger = logging.getLogger(__name__)

NEARBY_SEARCH_URL = "https://maps.googleapis.com/maps/api/place/nearbysearch/json"
PLACE_DETAILS_URL = "https://maps.googleapis.com/maps/api/place/details/json"

# Mapping catégories métier → types Google Places
GOOGLE_TYPE_MAP: dict[str, str] = {
    "restaurant":   "restaurant",
    "boulangerie":  "bakery",
    "coiffeur":     "hair_care",
    "plombier":     "plumber",
    "electricien":  "electrician",
    "médecin":      "doctor",
    "dentiste":     "dentist",
    "pharmacie":    "pharmacy",
    "hotel":        "lodging",
    "garage":       "car_repair",
    "fleuriste":    "florist",
    "librairie":    "book_store",
    "salle_sport":  "gym",
    "avocat":       "lawyer",
    "spa":          "spa",
    "bar":          "bar",
    "supermarche":  "supermarket",
    "taxi":         "taxi_stand",
    "veterinaire":  "veterinary_care",
}


def _fetch_page(params: dict) -> tuple[list[dict], str | None]:
    """Récupère une page de résultats et retourne (elements, next_page_token)."""
    try:
        resp = requests.get(
            NEARBY_SEARCH_URL,
            params=params,
            timeout=config.REQUEST_TIMEOUT,
            headers={"User-Agent": config.USER_AGENT},
        )
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as exc:
        logger.error("Erreur Google Places API: %s", exc)
        return [], None

    status = data.get("status")
    if status not in ("OK", "ZERO_RESULTS"):
        logger.error("Google Places status: %s — %s", status, data.get("error_message", ""))
        return [], None

    return data.get("results", []), data.get("next_page_token")


def _parse_place(place: dict, category: str) -> dict[str, Any]:
    """Extrait les informations d'un résultat Google Places."""
    geometry = place.get("geometry", {}).get("location", {})
    vicinity = place.get("vicinity", "")

    # Extraction ville depuis vicinity (format: "Rue X, Ville")
    city = vicinity.split(",")[-1].strip() if "," in vicinity else None

    return {
        "name": place.get("name", ""),
        "address": vicinity or None,
        "city": city,
        "phone": None,        # Disponible via Place Details API (quota séparé)
        "website": None,      # Idem
        "email": None,
        "category": category,
        "source": "google_places",
        "place_id": place.get("place_id"),
        "latitude": geometry.get("lat"),
        "longitude": geometry.get("lng"),
    }


def get_place_details(place_id: str) -> dict[str, Any]:
    """Récupère les détails d'un lieu (phone, website) via Place Details API."""
    if not config.GOOGLE_PLACES_API_KEY:
        return {}
    try:
        resp = requests.get(
            PLACE_DETAILS_URL,
            params={
                "place_id": place_id,
                "fields": "formatted_phone_number,website",
                "key": config.GOOGLE_PLACES_API_KEY,
            },
            timeout=config.REQUEST_TIMEOUT,
        )
        resp.raise_for_status()
        result = resp.json().get("result", {})
        return {
            "phone": result.get("formatted_phone_number"),
            "website": result.get("website"),
        }
    except requests.RequestException as exc:
        logger.warning("Place Details API error pour %s: %s", place_id, exc)
        return {}


def search_businesses(
    category: str,
    lat: float,
    lon: float,
    radius_m: int = 5000,
    max_results: int = 60,
    fetch_details: bool = False,
) -> list[dict[str, Any]]:
    """
    Recherche des entreprises via Google Places Nearby Search.

    Args:
        category: Clé du GOOGLE_TYPE_MAP
        lat/lon: Centre de la zone
        radius_m: Rayon en mètres (max 50 000)
        max_results: Nombre max de résultats
        fetch_details: Si True, appelle Place Details pour phone/website (consomme quota)

    Returns:
        Liste de dicts entreprises
    """
    if not config.GOOGLE_PLACES_API_KEY:
        logger.error("GOOGLE_PLACES_API_KEY non configurée. Utilisez Overpass à la place.")
        return []

    place_type = GOOGLE_TYPE_MAP.get(category)
    if not place_type:
        logger.warning("Catégorie '%s' non mappée pour Google Places.", category)
        return []

    params = {
        "location": f"{lat},{lon}",
        "radius": min(radius_m, 50000),
        "type": place_type,
        "key": config.GOOGLE_PLACES_API_KEY,
    }

    results: list[dict[str, Any]] = []
    next_token: str | None = None
    page = 0

    while len(results) < max_results:
        if next_token:
            # Google exige un délai avant d'utiliser le next_page_token
            time.sleep(2)
            params = {"pagetoken": next_token, "key": config.GOOGLE_PLACES_API_KEY}

        places, next_token = _fetch_page(params)
        for place in places:
            parsed = _parse_place(place, category)
            if fetch_details and parsed.get("place_id"):
                details = get_place_details(parsed["place_id"])
                parsed.update(details)
                time.sleep(config.REQUEST_DELAY)
            results.append(parsed)
            if len(results) >= max_results:
                break

        page += 1
        if not next_token or page >= 3:  # max 3 pages = 60 résultats
            break

    logger.info("Google Places: %d résultats pour '%s'", len(results), category)
    return results


def get_available_categories() -> list[str]:
    return list(GOOGLE_TYPE_MAP.keys())
