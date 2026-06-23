"""
Collecteur via l'API Overpass (OpenStreetMap) — 100% gratuit, pas de clé nécessaire.
Conforme aux CGU OSM : https://wiki.osmfoundation.org/wiki/Acceptable_Use_Policy
"""
import time
import logging
import urllib.parse
from typing import Any

import requests

from config import config

logger = logging.getLogger(__name__)

# Plusieurs miroirs Overpass (fallback si le premier est surchargé)
OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.openstreetmap.fr/api/interpreter",
]

# Mapping catégories métier → tags OSM
OSM_CATEGORY_MAP: dict[str, list[str]] = {
    "restaurant":      ['amenity=restaurant', 'amenity=cafe'],
    "boulangerie":     ['shop=bakery'],
    "coiffeur":        ['shop=hairdresser'],
    "plombier":        ['craft=plumber'],
    "electricien":     ['craft=electrician'],
    "médecin":         ['amenity=doctors'],
    "dentiste":        ['amenity=dentist'],
    "pharmacie":       ['amenity=pharmacy'],
    "hotel":           ['tourism=hotel'],
    "garage":          ['shop=car_repair'],
    "fleuriste":       ['shop=florist'],
    "librairie":       ['shop=books'],
    "salle_sport":     ['leisure=fitness_centre'],
    "avocat":          ['office=lawyer'],
    "comptable":       ['office=accountant'],
    "architecte":      ['office=architect'],
    "agence_immo":     ['office=estate_agent'],
    "supermarche":     ['shop=supermarket'],
    "epicerie":        ['shop=convenience'],
    "bar":             ['amenity=bar', 'amenity=pub'],
    "spa":             ['leisure=spa'],
    "traiteur":        ['shop=deli'],
    "taxi":            ['amenity=taxi'],
    "veterinaire":     ['amenity=veterinary'],
    "optique":         ['shop=optician'],
}


def _build_overpass_query(tags: list[str], lat: float, lon: float, radius_m: int) -> str:
    """Construit une requête Overpass QL pour les nodes/ways/relations matchant les tags."""
    filters = ""
    for tag in tags:
        key, _, val = tag.partition("=")
        for osm_type in ("node", "way", "relation"):
            filters += f'  {osm_type}["{key}"="{val}"](around:{radius_m},{lat},{lon});\n'

    return f"""[out:json][timeout:30];
(
{filters}
);
out center tags;"""


def _parse_element(elem: dict[str, Any], category: str) -> dict[str, Any] | None:
    """Extrait les informations d'un élément OSM."""
    tags = elem.get("tags", {})
    name = tags.get("name") or tags.get("brand")
    if not name:
        return None

    # Coordonnées
    if elem["type"] == "node":
        lat, lon = elem.get("lat"), elem.get("lon")
    else:
        center = elem.get("center", {})
        lat, lon = center.get("lat"), center.get("lon")

    # Adresse
    addr_parts = [
        tags.get("addr:housenumber", ""),
        tags.get("addr:street", ""),
    ]
    address = " ".join(p for p in addr_parts if p).strip() or None
    city = tags.get("addr:city") or tags.get("addr:town") or tags.get("addr:village")

    return {
        "name": name,
        "address": address,
        "city": city,
        "phone": tags.get("phone") or tags.get("contact:phone"),
        "website": tags.get("website") or tags.get("contact:website"),
        "email": tags.get("email") or tags.get("contact:email"),
        "category": category,
        "source": "overpass",
        "place_id": f"osm-{elem['type']}-{elem['id']}",
        "latitude": lat,
        "longitude": lon,
    }


def search_businesses(
    category: str,
    lat: float,
    lon: float,
    radius_m: int = 5000,
    max_results: int = 50,
) -> list[dict[str, Any]]:
    """
    Recherche des entreprises locales via Overpass API.

    Args:
        category: Clé du mapping OSM_CATEGORY_MAP (ex: "restaurant")
        lat/lon: Centre de la zone de recherche
        radius_m: Rayon en mètres
        max_results: Nombre max de résultats à retourner

    Returns:
        Liste de dicts avec les infos de chaque entreprise
    """
    tags = OSM_CATEGORY_MAP.get(category)
    if not tags:
        logger.warning("Catégorie inconnue: %s. Catégories disponibles: %s", category, list(OSM_CATEGORY_MAP))
        return []

    query = _build_overpass_query(tags, lat, lon, radius_m)
    logger.info("Requête Overpass pour '%s' autour de (%.4f, %.4f) rayon=%dm", category, lat, lon, radius_m)

    encoded = "data=" + urllib.parse.quote(query)
    headers = {
        "User-Agent": config.USER_AGENT,
        "Content-Type": "application/x-www-form-urlencoded",
    }
    data = None
    for attempt, endpoint in enumerate(OVERPASS_ENDPOINTS):
        try:
            if attempt > 0:
                time.sleep(3 * attempt)  # backoff entre endpoints
            resp = requests.post(
                endpoint,
                data=encoded,
                timeout=config.REQUEST_TIMEOUT + 20,
                headers=headers,
            )
            if resp.status_code == 406:
                logger.warning("Overpass %s surchargé (406), tentative suivante…", endpoint)
                continue
            resp.raise_for_status()
            data = resp.json()
            break
        except requests.RequestException as exc:
            logger.warning("Overpass %s indisponible: %s", endpoint, exc)
            continue

    if data is None:
        logger.error("Tous les endpoints Overpass ont échoué.")
        return []

    results: list[dict[str, Any]] = []
    for elem in data.get("elements", []):
        parsed = _parse_element(elem, category)
        if parsed:
            results.append(parsed)
        if len(results) >= max_results:
            break

    time.sleep(config.REQUEST_DELAY)
    logger.info("Overpass: %d résultats trouvés pour '%s'", len(results), category)
    return results


def get_available_categories() -> list[str]:
    return list(OSM_CATEGORY_MAP.keys())
