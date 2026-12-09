import logging
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
from langchain_core.tools import tool

from config.settings import settings

logger = logging.getLogger(__name__)


def _search_tavily(query: str) -> str:
    if not settings.TAVILY_API_KEY:
        return "Tavily: API key not configured."
    try:
        from tavily import TavilyClient

        client = TavilyClient(api_key=settings.TAVILY_API_KEY)
        result = client.search(query=query, search_depth="advanced", max_results=6)
        snippets = []
        for item in result.get("results", []):
            title = item.get("title", "")
            content = item.get("content", "")
            url = item.get("url", "")
            snippets.append(f"• {title}: {content[:280]} ({url})")
        return "Tavily results:\n" + ("\n".join(snippets) if snippets else "No results.")
    except Exception as exc:
        logger.error("Tavily search failed: %s", exc)
        return f"Tavily: search failed ({exc})."


def _search_serper(query: str) -> str:
    if not settings.SERPER_API_KEY:
        return "Serper: API key not configured."
    try:
        response = requests.post(
            "https://google.serper.dev/search",
            headers={"X-API-KEY": settings.SERPER_API_KEY, "Content-Type": "application/json"},
            json={"q": query, "num": 6},
            timeout=15,
        )
        response.raise_for_status()
        data = response.json()
        snippets = []
        for item in data.get("organic", []):
            snippets.append(
                f"• {item.get('title', '')}: {item.get('snippet', '')} ({item.get('link', '')})"
            )
        return "Serper web results:\n" + ("\n".join(snippets) if snippets else "No results.")
    except Exception as exc:
        logger.error("Serper search failed: %s", exc)
        return f"Serper: search failed ({exc})."


def _search_serper_places(query: str) -> str:
    """Serper Places often returns phone numbers for clinics/hospitals."""
    if not settings.SERPER_API_KEY:
        return "Serper Places: API key not configured."
    try:
        response = requests.post(
            "https://google.serper.dev/places",
            headers={"X-API-KEY": settings.SERPER_API_KEY, "Content-Type": "application/json"},
            json={"q": query},
            timeout=15,
        )
        response.raise_for_status()
        places = response.json().get("places") or []
        if not places:
            return "Serper Places: No places found."

        lines = []
        for place in places[:8]:
            name = place.get("title") or place.get("name") or "Unknown"
            phone = place.get("phoneNumber") or place.get("phone") or "phone not listed"
            address = place.get("address") or ""
            rating = place.get("rating")
            rating_count = place.get("ratingCount") or place.get("reviews")
            rating_txt = f"RATING: {rating}" if rating is not None else "RATING: not listed"
            if rating_count:
                rating_txt += f" ({rating_count} reviews)"
            category = place.get("category") or place.get("type") or ""
            lines.append(
                f"• {name} | PHONE: {phone} | {rating_txt} | {address}"
                + (f" | category: {category}" if category else "")
            )
        return "Serper Places (name/phone/rating):\n" + "\n".join(lines)
    except Exception as exc:
        logger.error("Serper places failed: %s", exc)
        return f"Serper Places: search failed ({exc})."


def _parallel_search(query: str) -> str:
    results = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = {
            pool.submit(_search_tavily, query): "tavily",
            pool.submit(_search_serper, query): "serper",
        }
        for future in as_completed(futures):
            results[futures[future]] = future.result()
    return f"{results.get('tavily', '')}\n\n{results.get('serper', '')}"


@tool
def web_health_search(query: str) -> str:
    """Search the live web for health information. Runs Tavily and Serper in PARALLEL.
    Use for up-to-date medical facts, treatments, guidelines, or general health research."""
    health_query = f"health medical {query}"
    return _parallel_search(health_query)


@tool
def search_hospitals(location: str, symptoms: str = "") -> str:
    """Find hospitals/clinics/doctors near a location WITH phone numbers, doctor names, and ratings.
    Runs Tavily + Serper web + Serper Places in PARALLEL."""
    specialty = symptoms.strip() if symptoms else "hospital clinic"
    web_query = (
        f"best {specialty} doctors hospitals clinics near {location} India "
        f"doctor name phone number appointment rating reviews helpline"
    )
    places_query = f"best {specialty} hospital clinic doctor {location} India"
    doctor_query = (
        f"top ophthalmologist OR {specialty} doctor near {location} India "
        f"name phone clinic rating"
        if specialty
        else f"top doctors near {location} India name phone rating"
    )
    # Reuse hospital search but enrich web query; places + dual web searches
    results = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {
            pool.submit(_search_tavily, web_query): "tavily",
            pool.submit(_search_serper, web_query): "serper",
            pool.submit(_search_serper, doctor_query): "doctors",
            pool.submit(_search_serper_places, places_query): "places",
        }
        for future in as_completed(futures):
            results[futures[future]] = future.result()
    return (
        f"{results.get('places', '')}\n\n"
        f"{results.get('doctors', '')}\n\n"
        f"{results.get('tavily', '')}\n\n"
        f"{results.get('serper', '')}\n\n"
        "IMPORTANT for the assistant: Prefer entries with PHONE, DOCTOR NAME, and RATING. "
        "In your WhatsApp reply list 3–5 options, each with: "
        "HOSPITAL/CLINIC, DOCTOR (if known), PHONE, RATING. "
        "Do not invent doctor names, phones, or ratings. If missing, write not listed."
    )
