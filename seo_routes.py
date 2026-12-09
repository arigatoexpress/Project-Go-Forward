"""Server-side SEO surface for the public SPA.

Search engines, social scrapers, and most AI crawlers do not execute
JavaScript, so the FastAPI layer — not React — must own per-URL titles,
descriptions, canonicals, Open Graph tags, JSON-LD structured data, a
crawlable content block, robots.txt, sitemap.xml, and HTTP status codes.

Strategy (see docs/SEO_MIGRATION.md for sources):
- Legacy texashomeoutlet.com detail URLs (/inventory-detail/<id>/...,
  /plan/<id>/...) stay alive at 200 as the canonical detail URLs — no
  redirect, no equity loss. The SPA already deep-links them client-side.
- Legacy /quote/... URLs 301 to their matching detail page.
- Unknown paths return HTTP 404 (with the SPA shell) to avoid soft-404s.
- Admin/operator routes are served with a noindex robots meta tag.

main.py wires this module via configure() and calls render_spa_response()
from the SPA catch-all. Business values come from config.yaml only.
"""

from __future__ import annotations

import html
import json
import logging
import math
import os
import re
import threading
import time
from datetime import date
from pathlib import Path
from urllib.parse import quote_plus, unquote, urlparse, urlsplit, urlunsplit

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response

from config_loader import (
    business_address,
    business_city,
    business_hours,
    business_legal_name,
    business_license,
    business_name,
    business_phone,
    business_state,
    business_street,
    business_zip,
    get_business,
)
from inventory_classification import normalize_inventory_classification
from tools.inventory_dedupe import is_preowned
from tools.lcp_image import LCP_IMAGE_PATH, hero_url_is_resizable
from tools.listing_urls import (
    attach_listing_urls,
    listing_lastmod,
    listing_page_images,
    listing_path,
    listing_photo_subject,
    match_instock_home,
    parse_home_path,
    stock_id,
)
from tools.photo_classifier import rewrite_media_url

router = APIRouter()

logger = logging.getLogger(__name__)

# ── Wiring (set by main.py at startup) ─────────────────────────────────────

_get_homes = None  # callable -> list[dict]; the merged public inventory
_get_canonical_base = None  # callable -> "https://host" (no trailing slash)
_index_html_path = "frontend/dist/index.html"


def configure(get_homes, get_canonical_base, index_html_path=None):
    global _get_homes, _get_canonical_base, _index_html_path
    _get_homes = get_homes
    _get_canonical_base = get_canonical_base
    if index_html_path:
        _index_html_path = index_html_path


def _base() -> str:
    return (_get_canonical_base() if _get_canonical_base else "").rstrip("/")


# ── Route taxonomy ──────────────────────────────────────────────────────────

# Public, indexable static routes: path -> (title, description)
_CITY_STATE = f"{business_city()}, {business_state()}"
# Neutral lines for facts the owner has not confirmed. Keep these exact.
_FINANCING_LINE = (
    "Ask our team about financing options. A lender reviews credit, income, and the "
    "land situation, and the lender decides whether a loan is approved."
)
_DELIVERY_LINE = "Delivery available, ask for details."
_WARRANTY_LINE = "Warranty coverage varies by manufacturer, ask a manager."
PUBLIC_ROUTES = {
    "/": (
        f"Manufactured Homes for Sale in {business_city()} | {business_name()}",
        f"Browse manufactured and mobile homes for sale at {business_name()} in "
        f"{_CITY_STATE}. Call or text {business_phone()} to confirm price, financing, "
        f"availability.",
    ),
    "/inventory": (
        f"Home Inventory in {_CITY_STATE} | {business_name()}",
        f"See the current manufactured and mobile home inventory at {business_name()} "
        f"in {_CITY_STATE}, including listed homes, pre-owned homes, and floorplans.",
    ),
    "/contact": (
        f"Contact {business_name()} — {_CITY_STATE}",
        f"Visit {business_name()}, {business_address()}. Call {business_phone()}. "
        f"Hours: {business_hours()}.",
    ),
    "/appointments": (
        f"Book a Showroom Visit | {business_name()}",
        f"Schedule a visit to the {business_name()} showroom in {_CITY_STATE} to "
        f"tour manufactured homes in person.",
    ),
    "/chat": (
        f"Chat with Tex — {business_name()} Home Finder",
        f"Ask Tex, the {business_name()} assistant, about manufactured homes, "
        f"pricing, and availability in {_CITY_STATE}.",
    ),
    "/about": (
        f"About Us | {business_name()}",
        f"Learn about {business_name()}, a licensed manufactured and mobile home "
        f"dealership in {_CITY_STATE} serving the Houston area.",
    ),
    "/financing": (
        f"Manufactured Home Financing in {business_city()} | {business_name()}",
        _FINANCING_LINE,
    ),
    "/faq": (
        f"Frequently Asked Questions | {business_name()}",
        f"Answers about manufactured homes, financing, delivery, warranty, and buying "
        f"from {business_name()} in {_CITY_STATE}.",
    ),
    "/warranty": (
        f"Warranty & Service | {business_name()}",
        f"{_WARRANTY_LINE} {business_name()} can walk through the paperwork "
        f"for the home you are considering.",
    ),
    "/delivery": (
        f"Delivery & Setup | {business_name()}",
        f"{_DELIVERY_LINE} {business_name()} can talk through transport, placement, "
        f"and site preparation for a specific address.",
    ),
    "/locations": (
        f"Locations | {business_name()}",
        "Town pages around the Huffman showroom, each with its county and direction "
        "from that lot, plus links to the other towns and the home inventory.",
    ),
    "/thank-you": (
        f"Thank you | {business_name()}",
        f"We received your request. {business_name()} in {_CITY_STATE} will follow up. "
        f"Call {business_phone()}.",
    ),
}

# Guessable thank-you URLs that used to 404. They are not separate pages.
_THANK_YOU_ALIASES = {
    "/thanks": "/thank-you",
    "/contact/thank-you": "/thank-you",
}

# Shared copy keeps server-rendered and React legal pages identical.
LEGAL_PAGES = json.loads(
    (Path(__file__).parent / "frontend/src/content/legalPages.json").read_text(encoding="utf-8")
)
for _page, _content in LEGAL_PAGES.items():
    PUBLIC_ROUTES[f"/{_page}"] = (
        f"{_content['title']} | {business_name()}",
        _content["description"],
    )

# Common legal URLs people and crawlers guess. Keys are lowercase, no trailing slash.
_LEGAL_REDIRECTS: dict[str, str] = {
    "/legal": "/privacy",
    "/privacy-policy": "/privacy",
    "/terms-of-use": "/terms",
    "/terms-of-service": "/terms",
    "/terms-and-conditions": "/terms",
}


def _crawlable_legal_block(page: str) -> str:
    content = LEGAL_PAGES[page]
    sections = "".join(
        f"<section><h2>{html.escape(heading)}</h2><p>{html.escape(text)}</p></section>"
        for heading, text in content["sections"]
    )
    return f"<main><h1>{html.escape(content['title'])}</h1>{sections}</main>"


# High-intent legacy category URLs that now resolve to real, inventory-backed
# landing pages instead of collapsing into the generic /inventory hub.
HOME_CATEGORY_PAGES = {
    "/single-wide": {
        "classification": "Single Wide",
        "heading": "Single Wide Manufactured Homes",
        "title": f"Single Wide Homes in {_CITY_STATE} | {business_name()}",
        "description": (
            f"Browse single wide manufactured and mobile homes at {business_name()} in "
            f"{_CITY_STATE}. Listed homes and orderable floorplans. Call {business_phone()} "
            "for price."
        ),
    },
    "/double-wide": {
        "classification": "Double Wide",
        "heading": "Double Wide Manufactured Homes",
        "title": f"Double Wide Homes in {_CITY_STATE} | {business_name()}",
        "description": (
            f"Browse double wide manufactured and mobile homes at {business_name()} in "
            f"{_CITY_STATE}. Listed homes and orderable floorplans. Call {business_phone()} "
            "for price."
        ),
    },
}

# Operator/admin SPA routes: served 200 but with a noindex robots meta.
NOINDEX_PREFIXES = (
    "/crm",
    "/documents",
    "/document-center",
    "/analytics",
    "/studio",
    "/ad-studio",
    "/system",
    "/getting-started",
    "/staff",
    "/team",
    "/guide",
    "/chat-history",
    "/manage-inventory",
    "/photos",
    "/copilot",
    "/ops-copilot",
    "/hub/",
    "/app/",
)

_DETAIL_RE = re.compile(r"^/(inventory-detail|plan)/(\d+)(/|$)", re.IGNORECASE)
_QUOTE_RE = re.compile(r"^/quote(/|$)", re.IGNORECASE)

# Legacy vendor (WordPress/Yoast) marketing, brand, and city/local pages from the
# OLD manufacturedhomes.com-era site. These hold real search equity + backlinks but
# have no 1:1 page on the new app, so they 301 to the closest relevant destination
# instead of hard-404ing (which would drop the rankings on cutover). Source of truth:
# the old site's live page-sitemap.xml, crawled 2026-06-12. Keys are normalized to a
# lowercase, no-trailing-slash path. Detail/plan/quote/inventory URLs are intentionally
# absent — they are already handled by the registry/regex logic in _render_spa_response.
# Re-crawl the old sitemap and extend this map before flipping DNS if pages changed.
_LEGACY_VENDOR_REDIRECTS: dict[str, str] = {
    # Brand / manufacturer showcase pages -> the unified inventory.
    "/tru-homes": "/inventory",
    "/clayton-homes": "/inventory",
    "/cavco-homes": "/inventory",
    "/cavco-homes-of-texas": "/inventory",
    "/champion-homes": "/inventory",
    "/skyline-homes": "/inventory",
    "/meridian-homes": "/inventory",
    "/new-vision-manufacturing": "/inventory",
    "/jessup-housing": "/inventory",
    "/southern-energy-homes": "/inventory",
    "/schult-homes-waco": "/inventory",
    # City / local-SEO landing pages -> inventory (local intent = browse homes).
    "/manufactured-homes-in-jasper-tx": "/inventory",
    "/manufactured-homes-in-lumberton-tx": "/inventory",
    # Category pages -> inventory.
    "/used-homes": "/inventory",
    "/pre-owned-homes": "/inventory",
    "/tiny-homes-cabin": "/inventory",
    "/red-tag-sales": "/inventory",
    "/floor-plans": "/inventory",
    "/homes": "/inventory",
    # Info / contact pages -> contact or new trust pages.
    "/about-us": "/about",
    "/contact-us": "/contact",
    "/contact-modal": "/contact",
    # "/financing" is now a real public page; trailing-slash redirect handles "/financing/".
    "/trade": "/contact",
    "/moving": "/contact",
    "/brochure": "/contact",
    # Boilerplate -> home.
    "/accessibility-statement": "/",
}


# ── Inventory-backed URL registry (cached) ──────────────────────────────────

_registry_lock = threading.Lock()
_registry_cache: dict | None = None
_registry_built_at = 0.0
_REGISTRY_TTL_S = 300


def _load_homes() -> tuple[list[dict], bool]:
    if not _get_homes:
        return [], True
    try:
        result = _get_homes()
        if isinstance(result, dict):
            homes = result.get("homes")
            inventory_ok = result.get("inventory_ok")
            if inventory_ok is None:
                inventory_ok = result.get("success", True)
            return homes if isinstance(homes, list) else [], inventory_ok is not False
        return result or [], True
    except Exception as e:
        logger.warning(f"SEO inventory fetch failed: {e}")
        return [], False


def _safe_homes() -> list[dict]:
    """Best-effort inventory for non-status-sensitive SEO helpers."""
    return _load_homes()[0]


def _legacy_path(url: str | None) -> str | None:
    if not url:
        return None
    path = urlparse(str(url)).path
    return path if path and path != "/" else None


def canonical_listing_path_for_id(home_id: str) -> str | None:
    """Public path for an inventory ``?home=`` id, when that home is listed.

    Shared links used to point at ``/inventory?home=<id>``, which serves the
    catalog page. The id matches the home's ``id`` field (the value the
    share button copies), then prefers the in-stock ``/homes/`` path.
    """
    token = str(home_id or "").strip()
    if not token or len(token) > 80 or any(char in token for char in "/\\?#&"):
        return None
    registry = _registry()
    if not registry.get("inventory_ok"):
        return None
    for home in registry["homes"]:
        if str(home.get("id") or "").strip() != token:
            continue
        for candidate in (listing_path(home), _legacy_path(home.get("detail_url"))):
            if candidate and candidate.startswith("/") and not candidate.startswith("//"):
                return candidate
        return None
    return None


def _detail_route_key(path: str | None) -> tuple[str, str] | None:
    match = _DETAIL_RE.match(path or "")
    return (match.group(1).lower(), match.group(2)) if match else None


def _build_registry() -> dict:
    """Map legacy routes to homes, canonical paths, and safe redirects."""
    detail_by_route: dict[tuple[str, str], dict] = {}
    detail_path_by_route: dict[tuple[str, str], str] = {}
    detail_alias_redirects: dict[tuple[str, str], str] = {}
    quote_redirects: dict[str, str] = {}
    quote_alias_redirects: dict[str, str] = {}
    homes, inventory_ok = _load_homes()
    attach_listing_urls(homes)
    instock_by_stock: dict[str, dict] = {}
    instock_path_by_stock: dict[str, str] = {}
    for home in homes:
        path_value = listing_path(home)
        identifier = stock_id(home)
        if path_value and identifier:
            instock_by_stock[identifier] = home
            instock_path_by_stock[identifier] = path_value
    for home in homes:
        dpath = _legacy_path(home.get("detail_url"))
        if not dpath:
            continue
        route_key = _detail_route_key(dpath)
        if not route_key:
            continue
        detail_by_route[route_key] = home
        detail_path_by_route[route_key] = dpath
        qpath = _legacy_path(home.get("quote_url"))
        if qpath:
            quote_redirects[qpath.rstrip("/")] = dpath

    # Catalog de-duplication keeps one canonical home but preserves legacy URLs
    # from the suppressed exact-model rows. Canonical route keys always win on a
    # collision; aliases exist only to recover otherwise-dead product URLs.
    for home in homes:
        dpath = _legacy_path(home.get("detail_url"))
        canonical_key = _detail_route_key(dpath)
        if not canonical_key or detail_by_route.get(canonical_key) is not home:
            continue
        canonical_path = detail_path_by_route[canonical_key]
        detail_aliases = home.get("legacy_detail_aliases")
        if isinstance(detail_aliases, list):
            for value in detail_aliases:
                alias_path = _legacy_path(value) if isinstance(value, str) else None
                alias_key = _detail_route_key(alias_path)
                if alias_key and alias_key not in detail_by_route:
                    detail_alias_redirects.setdefault(alias_key, canonical_path)
        quote_aliases = home.get("legacy_quote_aliases")
        if isinstance(quote_aliases, list):
            for value in quote_aliases:
                alias_path = _legacy_path(value) if isinstance(value, str) else None
                if alias_path and _QUOTE_RE.match(alias_path):
                    alias_key = alias_path.rstrip("/")
                    if alias_key not in quote_redirects:
                        quote_alias_redirects.setdefault(alias_key, canonical_path)

    return {
        "homes": homes,
        "inventory_ok": inventory_ok,
        "detail_by_route": detail_by_route,
        "detail_path_by_route": detail_path_by_route,
        "detail_alias_redirects": detail_alias_redirects,
        "quote_redirects": quote_redirects,
        "quote_alias_redirects": quote_alias_redirects,
        "instock_by_stock": instock_by_stock,
        "instock_path_by_stock": instock_path_by_stock,
    }


def _registry() -> dict:
    global _registry_cache, _registry_built_at
    now = time.time()
    if _registry_cache is not None and now - _registry_built_at < _REGISTRY_TTL_S:
        return _registry_cache
    with _registry_lock:
        if _registry_cache is None or now - _registry_built_at >= _REGISTRY_TTL_S:
            _registry_cache = _build_registry()
            _registry_built_at = now
    return _registry_cache


# ── JSON-LD builders ────────────────────────────────────────────────────────


def _business_id() -> str:
    return _base() + "/#dealership"


def _website_id() -> str:
    return _base() + "/#website"


def _local_business_jsonld() -> dict:
    data = {
        "@context": "https://schema.org",
        "@type": "LocalBusiness",
        "@id": _business_id(),
        "name": business_name(),
        "description": "Manufactured and mobile home dealership",
        "url": _base() + "/",
        "telephone": business_phone(),
        "address": {
            "@type": "PostalAddress",
            "streetAddress": business_street(),
            "addressLocality": business_city(),
            "addressRegion": business_state(),
            "postalCode": business_zip(),
            "addressCountry": "US",
        },
    }
    hours = (get_business() or {}).get("hours_structured")
    if hours:
        data["openingHoursSpecification"] = [
            {
                "@type": "OpeningHoursSpecification",
                "dayOfWeek": spec.get("days", []),
                "opens": spec.get("opens"),
                "closes": spec.get("closes"),
            }
            for spec in hours
        ]
    special = (get_business() or {}).get("special_hours")
    if special:
        data["specialOpeningHoursSpecification"] = [
            {
                "@type": "OpeningHoursSpecification",
                "validFrom": spec.get("date"),
                "validThrough": spec.get("date"),
                "opens": spec.get("opens"),
                "closes": spec.get("closes"),
            }
            for spec in special
            if spec.get("date")
        ]
    biz = get_business() or {}
    geo = biz.get("geo")
    if geo and geo.get("latitude") and geo.get("longitude"):
        data["geo"] = {
            "@type": "GeoCoordinates",
            "latitude": geo["latitude"],
            "longitude": geo["longitude"],
        }
    # Recommended LocalBusiness fields Google uses for local-pack/maps placement.
    # All config-driven (config.yaml business.*); each only emitted when present.
    if biz.get("email"):
        data["email"] = biz["email"]
    if biz.get("price_range"):
        data["priceRange"] = biz["price_range"]
    if biz.get("area_served"):
        data["areaServed"] = [{"@type": "City", "name": c} for c in biz["area_served"]]
    same_as = [s for s in (biz.get("same_as") or []) if s]
    if same_as:
        data["sameAs"] = same_as
    image = os.environ.get("OG_IMAGE_URL") or biz.get("image")
    if image:
        data["image"] = image if str(image).startswith("http") else _base() + str(image)
    # Organization-level entity signals (LocalBusiness inherits from Organization)
    # — richer knowledge-graph understanding for Google. All accurate + additive;
    # none are price/review data, so no structured-data policy risk.
    logo = biz.get("logo_url")
    if logo:
        data["logo"] = logo if str(logo).startswith("http") else _base() + str(logo)
    data["contactPoint"] = {
        "@type": "ContactPoint",
        "telephone": business_phone(),
        "contactType": "sales",
        "areaServed": "US-TX",
        "availableLanguage": ["English"],
    }
    data["knowsAbout"] = [
        "Manufactured homes",
        "Mobile homes",
    ]
    return data


def _website_jsonld() -> dict:
    """One site entity. Search is on-page, so there is no SearchAction URL."""
    return {
        "@context": "https://schema.org",
        "@type": "WebSite",
        "@id": _website_id(),
        "name": business_name(),
        "url": _base() + "/",
        "publisher": {"@id": _business_id()},
    }


def _webpage_jsonld(name: str, description: str, path: str, *, page_type: str = "WebPage") -> dict:
    url = _base() + (path if path != "/" else "/")
    return {
        "@context": "https://schema.org",
        "@type": page_type,
        "@id": url + "#webpage",
        "url": url,
        "name": name,
        "description": description,
        "isPartOf": {"@id": _website_id()},
        "about": {"@id": _business_id()},
    }


def _service_area_jsonld(city: str, path: str) -> dict:
    """Town page for shoppers in this city. The showroom stays in Huffman."""
    return {
        "@context": "https://schema.org",
        "@type": "Service",
        "name": f"Manufactured and mobile homes in {city}, TX",
        "serviceType": "Manufactured home sales",
        "url": _base() + path,
        "provider": {"@id": _business_id()},
        "areaServed": {"@type": "City", "name": city},
    }


def _breadcrumb_trail(items: list[tuple[str, str]]) -> dict:
    return {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": index, "name": name, "item": url}
            for index, (name, url) in enumerate(items, start=1)
        ],
    }


def _first_image(home: dict) -> str | None:
    """Return the first public photo for OG / JSON-LD.

    Used homes use the same own-photo picker as ``/homes/`` pages so social
    cards never show a manufacturer catalog shot. New homes keep catalog
    heroes.
    """
    if is_preowned(home):
        images = listing_page_images(home)
        return images[0] if images else None
    candidates: list[str] = []
    for key in ("hero_image", "image_url"):
        if home.get(key):
            candidates.append(str(home[key]))
    photos = home.get("real_photos") or home.get("photos") or home.get("gallery_images")
    if isinstance(photos, list):
        for item in photos:
            if isinstance(item, dict):
                candidates.append(str(item.get("url") or ""))
            else:
                candidates.append(str(item or ""))
    for raw in candidates:
        rewritten = rewrite_media_url(raw)
        if rewritten:
            return rewritten
    return None


def _inventory_lcp_href() -> str | None:
    """URL to preload for the hero that React paints full-bleed.

    A resizable hero is served from this app as one small JPEG. Other heroes
    keep their original URL. A width query is never invented for the CDN.
    """
    hero = _inventory_hero_image()
    if not hero:
        return None
    if hero_url_is_resizable(hero):
        return LCP_IMAGE_PATH
    return hero


def _inventory_hero_image() -> str | None:
    """Return the image React will prioritize on the public inventory hero."""
    homes = _safe_homes()
    for home in homes:
        availability = home.get("inventory_kind")
        is_orderable = availability == "orderable_floorplan" or home.get("status") == "Orderable"
        image = _first_image(home)
        if image and not is_orderable:
            return image
    for home in homes:
        image = _first_image(home)
        if image:
            return image
    return None


def _phone_digits() -> str:
    digits = re.sub(r"\D", "", business_phone() or "")
    if len(digits) == 10:
        digits = "1" + digits
    return digits


def _tel_href() -> str:
    digits = _phone_digits()
    return f"tel:+{digits}" if digits else "tel:"


def _sms_href(home: dict | None = None) -> str:
    digits = _phone_digits()
    name = ""
    if isinstance(home, dict) and home.get("model_name"):
        name = f" the {home.get('model_name')}"
    body = quote_plus(f"Hi, I'm interested in{name} at {business_name()}.")
    base = f"sms:+{digits}" if digits else "sms:"
    return f"{base}?&body={body}"


_CALL_FOR_PRICE_RE = re.compile(r"^call\s+for\s+pric(?:e|ing)$", re.IGNORECASE)
_DOLLAR_AMOUNT_RE = re.compile(r"\$\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)")


def _is_call_for_price_label(value) -> bool:
    text = re.sub(r"\s+", " ", str(value or "").strip())
    return not text or bool(_CALL_FOR_PRICE_RE.match(text))


# Catalog rows sometimes store a missing factory as the word "Unknown".
# That is not a manufacturer a shopper can call. Leave real names, including
# "Pre-Owned", alone.
_PLACEHOLDER_MANUFACTURERS = frozenset(
    {
        "unknown",
        "n/a",
        "na",
        "n.a.",
        "tbd",
        "none",
        "null",
        "undefined",
        "various",
    }
)


def _public_manufacturer(value) -> str:
    text = str(value or "").strip()
    if not text or text.casefold() in _PLACEHOLDER_MANUFACTURERS:
        return ""
    return text


def _public_count(value) -> str | None:
    """Whole counts print as 2, not 2.0. Halves such as 2.5 stay. Zero is blank."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            number = float(text)
        except ValueError:
            return text
    else:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
    if not math.isfinite(number) or number <= 0:
        return None
    if number.is_integer():
        return str(int(number))
    return f"{number:g}"


def _spec_count_phrase(value, noun: str) -> str | None:
    rendered = _public_count(value)
    if not rendered:
        return None
    return f"{rendered} {noun}"


def _public_square_feet(specs: dict) -> str | None:
    return _public_count(specs.get("sqft")) or _public_count(specs.get("sq_ft"))


def _crawlable_link_extra(home: dict) -> str:
    specs = home.get("specs") or {}
    parts = (
        _spec_count_phrase(specs.get("beds"), "bed"),
        _spec_count_phrase(specs.get("baths"), "bath"),
        _public_manufacturer(home.get("manufacturer")),
    )
    return " · ".join(part for part in parts if part)


def _public_fact_rows(specs: dict) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    beds = _public_count(specs.get("beds"))
    if beds:
        rows.append(("Beds", beds))
    baths = _public_count(specs.get("baths"))
    if baths:
        rows.append(("Baths", baths))
    dimensions = str(specs.get("dimensions") or "").strip()
    if dimensions:
        rows.append(("Dimensions", dimensions))
    square_feet = _public_square_feet(specs)
    if square_feet:
        rows.append(("Square feet", square_feet))
    return rows


def _visible_dollar_amount(display: str) -> float | None:
    match = _DOLLAR_AMOUNT_RE.search(str(display or ""))
    if not match:
        return None
    try:
        return float(match.group(1).replace(",", ""))
    except ValueError:
        return None


_NONFINITE_PRICE_TEXT = frozenset({"nan", "inf", "-inf", "+inf", "infinity", "-infinity"})


def _is_finite_positive(price: float | None) -> bool:
    """True only for a real number greater than zero.

    NaN and infinities must be rejected before ``<=`` or ``abs`` comparisons.
    ``float("NaN") <= 0`` and ``abs(float("NaN") - shown) > 0.5`` are both
    false, so a comparison-only guard treats NaN as a valid Offer price.
    """
    return isinstance(price, int | float) and math.isfinite(price) and price > 0


def _offer_price_text(price: float | None) -> str | None:
    """Whole-dollar Offer price text, or None when it is not a real price."""
    if isinstance(price, bool) or not _is_finite_positive(price):
        return None
    text = f"{price:.0f}"
    if text.lower() in _NONFINITE_PRICE_TEXT or not text.isdecimal():
        return None
    return text


def _shown_offer_price(home: dict) -> float | None:
    """Numeric Offer price only when the page shows that same dollar amount.

    Call for Price, a blank price, a non-finite price (NaN or infinity,
    including the strings "nan" and "inf"), or a price_value that does not
    match the visible price never becomes Product or Offer markup (issue #398).
    """
    visible = str(home.get("display_price") or "").strip()
    if _is_call_for_price_label(visible):
        return None
    shown = _visible_dollar_amount(visible)
    if not _is_finite_positive(shown):
        return None
    raw = home.get("price_value")
    try:
        price = float(raw) if raw is not None else None
    except (TypeError, ValueError) as e:
        logger.warning(
            f"SEO _product_jsonld: unparseable price_value {raw!r}, omitting Product JSON-LD: {e}"
        )
        return None
    if price is not None and not math.isfinite(price):
        logger.warning(
            f"SEO _product_jsonld: non-finite price_value {raw!r}, omitting Product JSON-LD"
        )
        return None
    if not _is_finite_positive(price) or abs(price - shown) > 0.5:
        return None
    return price


def _product_jsonld(home: dict, canonical_url: str) -> dict | None:
    # Google's Product snippet requires one of offers/review/aggregateRating, and
    # a valid Offer REQUIRES a real price. A Call for Price page has no public
    # price and no per-home ratings, so it gets no Product markup. A hidden
    # price_value must not leak into an Offer the page does not show.
    price = _shown_offer_price(home)
    price_text = _offer_price_text(price)
    if price_text is None:
        return None

    specs = home.get("specs") or {}
    bits = []
    beds = _spec_count_phrase(specs.get("beds"), "bed")
    if beds:
        bits.append(beds)
    baths = _spec_count_phrase(specs.get("baths"), "bath")
    if baths:
        bits.append(baths)
    if specs.get("dimensions"):
        bits.append(str(specs["dimensions"]))
    description = home.get("description") or (
        f"{home.get('model_name', 'Manufactured home')} ({', '.join(bits)}) at "
        f"{business_name()} in {_CITY_STATE}."
    )
    data = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": home.get("model_name") or "Manufactured Home",
        "description": str(description)[:300],
        "url": canonical_url,
    }
    manufacturer = _public_manufacturer(home.get("manufacturer"))
    if manufacturer:
        data["brand"] = {"@type": "Brand", "name": manufacturer}
    image = _first_image(home)
    if image:
        data["image"] = image
    offer = {
        "@type": "Offer",
        "price": price_text,
        "priceCurrency": "USD",
        "url": canonical_url,
    }
    status = str(home.get("status", "")).lower()
    if "order" in status:
        offer["availability"] = "https://schema.org/PreOrder"
    elif any(token in status for token in ("sold", "unavailable")):
        offer["availability"] = "https://schema.org/OutOfStock"
    elif home.get("availability_verified") is True:
        offer["availability"] = "https://schema.org/InStock"
    data["offers"] = offer
    return data


# ── Head + crawlable-body rendering ────────────────────────────────────────

_TITLE_RE = re.compile(r"<title>.*?</title>", re.DOTALL)
_DESC_RE = re.compile(r'<meta\s+name="description"[^>]*/?>')

_shell_cache: tuple[float, str] | None = None


def _without_shell_verification(shell: str) -> str:
    """Drop verification tags and placeholder comments baked into the SPA shell.

    Real tokens are added per request by _site_verification_meta_tags(). A
    leftover TODO token in dist/index.html must not reach a crawler.
    """
    kept = []
    for line in shell.splitlines(keepends=True):
        lowered = line.lower()
        if (
            "google-site-verification" in lowered
            or "msvalidate.01" in lowered
            or "todo_google_search_console_token" in lowered
            or "todo_bing_webmaster_token" in lowered
        ):
            continue
        kept.append(line)
    return "".join(kept)


def _shell() -> str:
    """dist/index.html, cached on mtime so deploys pick up new bundles."""
    global _shell_cache
    try:
        mtime = os.path.getmtime(_index_html_path)
        if _shell_cache and _shell_cache[0] == mtime:
            return _shell_cache[1]
        with open(_index_html_path, encoding="utf-8") as f:
            content = _without_shell_verification(f.read())
        _shell_cache = (mtime, content)
        return content
    except OSError as e:
        logger.warning(
            f"SEO _shell: cannot read index shell {_index_html_path!r}, using minimal fallback: {e}"
        )
        return '<!doctype html><html><head><title></title></head><body><div id="root"></div></body></html>'


# ── Analytics / ad-pixel injection (opt-in, runtime env-gated) ──────────────
#
# Snippets are emitted server-side here (this module already owns <head>
# injection for every SPA navigation) so an operator activates a tag at Cloud
# Run RUNTIME with `--update-env-vars` and ZERO rebuild. Google measurement and
# Ads conversion tags stay off unless the matching flag is explicitly true AND
# the ID matches a strict format. A set or malformed ID with the flag off or
# false emits no markup and no CSP change. IDs are NEVER hardcoded. Pixels load
# only on indexable pages (see _head_block), plus the noindex /thank-you
# conversion page, so they never fire on operator/admin/CRM/404 surfaces.
#
# OPERATOR/LEGAL GATE: IDs remain runtime configuration, but the browser now
# defaults every storage category to denied and does not fetch a third-party
# tag until the visitor explicitly grants the shared first-party consent key.
# Activation still requires operator review of the public privacy copy and the
# vendor account settings; code alone must never turn on a paid campaign.

_GA4_RE = re.compile(r"^G-[A-Z0-9]{4,15}$")
_GTM_RE = re.compile(r"^GTM-[A-Z0-9]{4,10}$")
_META_PIXEL_RE = re.compile(r"^\d{8,20}$")
_TIKTOK_PIXEL_RE = re.compile(r"^[A-Za-z0-9]{16,30}$")
# AW- plus digits. Too-short and non-digit values fail closed.
_ADS_CONVERSION_ID_RE = re.compile(r"^AW-\d{4,20}$")
# Ads UI conversion labels. Slashes, spaces, and markup fail closed.
_ADS_LABEL_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
_ADS_LABEL_ENVS = (
    "GOOGLE_ADS_CONVERSION_LABEL_LEAD",
    "GOOGLE_ADS_CONVERSION_LABEL_CALL",
    "GOOGLE_ADS_CONVERSION_LABEL_THANKYOU",
)
_FLAG_TRUE = frozenset({"1", "true", "yes", "on"})

_ANALYTICS_IDS = (
    ("GA4_MEASUREMENT_ID", _GA4_RE),
    ("GTM_CONTAINER_ID", _GTM_RE),
    ("META_PIXEL_ID", _META_PIXEL_RE),
    ("TIKTOK_PIXEL_ID", _TIKTOK_PIXEL_RE),
)

# Extra CSP hosts each tag needs, added ONLY when that ID is validly set.
# img-src already allows `https:` so pixel images need no addition.
_ANALYTICS_CSP = {
    "GA4_MEASUREMENT_ID": {
        "script-src": ("https://www.googletagmanager.com",),
        "connect-src": (
            "https://www.google-analytics.com",
            "https://*.google-analytics.com",
            "https://*.analytics.google.com",
        ),
    },
    "GTM_CONTAINER_ID": {
        "script-src": ("https://www.googletagmanager.com",),
        "connect-src": ("https://www.googletagmanager.com",),
    },
    "META_PIXEL_ID": {
        "script-src": ("https://connect.facebook.net",),
        "connect-src": ("https://www.facebook.com",),
    },
    "TIKTOK_PIXEL_ID": {
        "script-src": ("https://analytics.tiktok.com",),
        "connect-src": ("https://analytics.tiktok.com",),
    },
    "GOOGLE_ADS_CONVERSION_ID": {
        "script-src": (
            "https://www.googletagmanager.com",
            "https://www.googleadservices.com",
            "https://googleads.g.doubleclick.net",
            "https://www.google.com",
        ),
        "connect-src": (
            "https://www.google.com",
            "https://www.googleadservices.com",
            "https://googleads.g.doubleclick.net",
            "https://stats.g.doubleclick.net",
            "https://pagead2.googlesyndication.com",
            "https://www.google-analytics.com",
            "https://www.googletagmanager.com",
        ),
    },
}


def _flag_enabled(name: str) -> bool:
    """True only for an explicit opt-in. Unset, blank, and false stay off."""
    return (os.environ.get(name) or "").strip().lower() in _FLAG_TRUE


def _clean_id(env_name: str, pattern: re.Pattern) -> str | None:
    """Return the env value only if present AND format-valid, else None.

    A malformed / leftover value is treated as unset: no markup is emitted and
    the CSP is not widened for it.
    """
    raw = (os.environ.get(env_name) or "").strip()
    return raw if raw and pattern.match(raw) else None


_logged_dual_google_loader = False


def _analytics_ids() -> dict:
    """Validated analytics IDs that are currently active (empty when none).

    Google gets exactly one loader. When both ``GA4_MEASUREMENT_ID`` and
    ``GTM_CONTAINER_ID`` are valid, only the GA4 id is emitted so the same
    page view is not collected twice. Meta and TikTok stay independent.
    """
    global _logged_dual_google_loader
    out = {}
    ga4_tags = _flag_enabled("THO_GA4_TAGS_ENABLED")
    for env_name, pattern in _ANALYTICS_IDS:
        if env_name in {"GA4_MEASUREMENT_ID", "GTM_CONTAINER_ID"} and not ga4_tags:
            continue
        val = _clean_id(env_name, pattern)
        if val:
            out[env_name] = val
    if "GA4_MEASUREMENT_ID" in out and "GTM_CONTAINER_ID" in out:
        if not _logged_dual_google_loader:
            logger.warning(
                "Both GA4_MEASUREMENT_ID and GTM_CONTAINER_ID are valid; "
                "loading only GA4_MEASUREMENT_ID"
            )
            _logged_dual_google_loader = True
        del out["GTM_CONTAINER_ID"]
    if _flag_enabled("THO_ADS_CONVERSIONS_ENABLED"):
        conversion_id = _clean_id("GOOGLE_ADS_CONVERSION_ID", _ADS_CONVERSION_ID_RE)
        if conversion_id:
            out["GOOGLE_ADS_CONVERSION_ID"] = conversion_id
            for env_name in _ADS_LABEL_ENVS:
                label = _clean_id(env_name, _ADS_LABEL_RE)
                if label:
                    out[env_name] = label
            # Enhanced conversions are an Ads feature. The flag alone does not
            # hash or send anything unless a valid conversion ID is also on.
            if _flag_enabled("THO_ENHANCED_CONVERSIONS_ENABLED"):
                out["enhanced_conversions"] = True
    return out


def analytics_csp_sources() -> dict:
    """Extra CSP hosts for the validly-configured tags (uses the SAME _clean_id
    gate as the snippet). Returns {} when none are set, so main.py's CSP header
    is byte-identical to today until an operator sets a valid ID."""
    extra: dict[str, set] = {}
    for env_name in _analytics_ids():
        for directive, hosts in _ANALYTICS_CSP.get(env_name, {}).items():
            extra.setdefault(directive, set()).update(hosts)
    return {k: sorted(v) for k, v in extra.items()}


# First-party consent-gated analytics bootstrap, served as an EXTERNAL script
# from /tho-analytics.js so the CSP can drop 'unsafe-inline' from script-src
# (COD-153). The per-deploy config (validated IDs only) rides in an inert
# <script type="application/json"> data block, which CSP does not execute.
# Behavior is unchanged: consent defaults to denied and no vendor JavaScript
# is fetched until tho_analytics_consent_v1 is explicitly "granted".
ANALYTICS_BOOTSTRAP_PATH = "/tho-analytics.js"
_ANALYTICS_BOOTSTRAP_JS = """(function(w,d){
var el=d.getElementById('tho-analytics-config');if(!el)return;
var c;try{c=JSON.parse(el.textContent||'{}')}catch(e){return;}
if(!c||typeof c!=='object')return;

var KEY='tho_analytics_consent_v1',loaded=false;
var UTM_KEY='tho_utm';
var UTM_FIELDS=['utm_source','utm_medium','utm_campaign','utm_content','utm_term'];
var CLICK_FIELDS=['gclid','gbraid','wbraid'];
var CLICK_RE=/^[A-Za-z0-9._~-]{6,200}$/;
w.__THO_ANALYTICS_CONFIGURED__=true;
w.dataLayer=w.dataLayer||[];
w.gtag=w.gtag||function(){w.dataLayer.push(arguments);};
var denied={analytics_storage:'denied',ad_storage:'denied',ad_user_data:'denied',ad_personalization:'denied'};
// Housing advertisers do not turn on personalized ads after measurement consent.
var granted={analytics_storage:'granted',ad_storage:'granted',ad_user_data:'granted',ad_personalization:'denied'};
w.gtag('consent','default',denied);
function persistCampaign(){
 try{
  if(w.sessionStorage.getItem(UTM_KEY))return;
  var p=new URLSearchParams(w.location.search),out={},i,v;
  for(i=0;i<UTM_FIELDS.length;i++){v=p.get(UTM_FIELDS[i]);if(v)out[UTM_FIELDS[i]]=v.slice(0,200);}
  for(i=0;i<CLICK_FIELDS.length;i++){v=p.get(CLICK_FIELDS[i]);if(v&&CLICK_RE.test(v))out[CLICK_FIELDS[i]]=v;}
  if(d.referrer)out.referrer=String(d.referrer).slice(0,200);
  if(Object.keys(out).length)w.sessionStorage.setItem(UTM_KEY,JSON.stringify(out));
 }catch(e){}
}
function restoreCampaignQuery(){
 try{
  var stored=JSON.parse(w.sessionStorage.getItem(UTM_KEY)||'null');
  if(!stored||typeof stored!=='object')return;
  var url=new URL(w.location.href),changed=false,i,key,val,fields=UTM_FIELDS.concat(CLICK_FIELDS);
  for(i=0;i<fields.length;i++){
   key=fields[i];val=stored[key];
   if(typeof val!=='string'||!val)continue;
   if(CLICK_FIELDS.indexOf(key)>=0&&!CLICK_RE.test(val))continue;
   if(val.length>200)val=val.slice(0,200);
   if(url.searchParams.get(key)!==val){url.searchParams.set(key,val);changed=true;}
  }
  if(changed)w.history.replaceState(w.history.state,'',url.pathname+url.search+url.hash);
 }catch(e){}
}
persistCampaign();
function add(src){var s=d.createElement('script');s.async=true;s.src=src;(d.head||d.documentElement).appendChild(s);}
function loadGoogle(){
 var ga=c.GA4_MEASUREMENT_ID,gtm=c.GTM_CONTAINER_ID,aw=c.GOOGLE_ADS_CONVERSION_ID;
 if(ga||aw){
  add('https://www.googletagmanager.com/gtag/js?id='+(ga||aw));
  w.gtag('js',new Date());
  if(ga)w.gtag('config',ga,{send_page_view:false,page_location:w.location.href});
  if(aw)w.gtag('config',aw,{send_page_view:false});
 }
 if(gtm){w.dataLayer.push({'gtm.start':new Date().getTime(),event:'gtm.js'});add('https://www.googletagmanager.com/gtm.js?id='+gtm);}
}
function loadMeta(){var id=c.META_PIXEL_ID;if(!id)return;
 !function(f,b,e,v,n,t,s){if(f.fbq)return;n=f.fbq=function(){n.callMethod?n.callMethod.apply(n,arguments):n.queue.push(arguments)};
 if(!f._fbq)f._fbq=n;n.push=n;n.loaded=true;n.version='2.0';n.queue=[];t=b.createElement(e);t.async=true;t.src=v;
 s=b.getElementsByTagName(e)[0];s.parentNode.insertBefore(t,s)}(w,d,'script','https://connect.facebook.net/en_US/fbevents.js');
 w.fbq('consent','grant');w.fbq('init',id);w.fbq('track','PageView');
}
function loadTikTok(){var id=c.TIKTOK_PIXEL_ID;if(!id)return;
 !function(w,d,t){w.TiktokAnalyticsObject=t;var ttq=w[t]=w[t]||[];ttq.methods=['page','track','identify','instances','debug','on','off','once','ready','alias','group','enableCookie','disableCookie'];
 ttq.setAndDefer=function(t,e){t[e]=function(){t.push([e].concat(Array.prototype.slice.call(arguments,0)))}};
 for(var i=0;i<ttq.methods.length;i++)ttq.setAndDefer(ttq,ttq.methods[i]);ttq.load=function(e){var i='https://analytics.tiktok.com/i18n/pixel/events.js';
 var o=d.createElement('script');o.type='text/javascript';o.async=true;o.src=i+'?sdkid='+e+'&lib='+t;(d.head||d.documentElement).appendChild(o)};
 ttq.load(id);ttq.enableCookie();ttq.page()}(w,d,'ttq');
}
w.__THO_ENABLE_ANALYTICS__=function(){w.__THO_ANALYTICS_CONSENT__='granted';w.gtag('consent','update',granted);if(loaded)return;loaded=true;restoreCampaignQuery();loadGoogle();loadMeta();loadTikTok();};
w.__THO_DISABLE_ANALYTICS__=function(){w.__THO_ANALYTICS_CONSENT__='denied';w.gtag('consent','update',denied);if(w.fbq)w.fbq('consent','revoke');if(w.ttq&&w.ttq.disableCookie)w.ttq.disableCookie();};
var pref=null;try{pref=w.localStorage.getItem(KEY)}catch(e){}
w.__THO_ANALYTICS_CONSENT__=pref==='granted'?'granted':pref==='denied'?'denied':null;
if(pref==='granted')w.__THO_ENABLE_ANALYTICS__();
})(window,document);
"""


def _analytics_head() -> str:
    """Consent-gated loader for whichever analytics IDs are validly set.

    Google tags also require an explicit flag. ``THO_GA4_TAGS_ENABLED`` must
    be true before ``GA4_MEASUREMENT_ID`` (``G-`` plus 4–15 uppercase letters
    or digits) or ``GTM_CONTAINER_ID`` (``GTM-`` plus 4–10 uppercase letters or
    digits) is emitted. ``THO_ADS_CONVERSIONS_ENABLED`` must be true before
    ``GOOGLE_ADS_CONVERSION_ID`` (``AW-`` plus 4–20 digits) is emitted.
    Unset, blank, false, and malformed values emit no tag and no ID.
    Do not hardcode an ID.

    Emits an inert JSON config block plus a first-party external bootstrap
    (``/tho-analytics.js``); no inline executable script. The bootstrap
    defaults Google's consent signals to denied and does not fetch Google,
    Meta, or TikTok JavaScript until ``tho_analytics_consent_v1`` is explicitly
    ``granted``. This is intentionally stricter than cookieless/advanced mode.
    """
    ids = _analytics_ids()
    if not ids:
        # No GA4_MEASUREMENT_ID or GTM_CONTAINER_ID (and no other valid pixel).
        return ""
    # Values have already passed strict alphanumeric ID regexes. JSON encoding
    # with "<" escaped means the data block can never break out of <script>.
    config = json.dumps(ids, separators=(",", ":")).replace("<", "\\u003c")
    return (
        '<script type="application/json" id="tho-analytics-config">'
        + config
        + "</script>\n    "
        + f'<script src="{ANALYTICS_BOOTSTRAP_PATH}"></script>'
    )


def _default_og_image() -> str | None:
    """Brand social-share image (og:image / twitter:image) from OG_IMAGE_URL.

    Defaults to the bundled /og-card.png (a real 1200x630 raster shipped in
    the frontend build, so code + asset deploy atomically and the URL cannot
    dangle). OG_IMAGE_URL overrides it; setting it to an empty string opts
    out entirely. A relative value (starts with "/") is resolved against the
    canonical base so the emitted URL is absolute, as social scrapers
    require — scrapers reject SVG, keep this a raster.
    """
    raw = os.environ.get("OG_IMAGE_URL", "/og-card.png").strip()
    if not raw:
        return None
    return _base() + raw if raw.startswith("/") else raw


def _public_share_image(url: str | None) -> str | None:
    """Absolute https URL for og:image, or None when it must not be advertised.

    Relative paths such as ``/api/inventory/photos/...`` become
    ``https://www.texashomeoutlet.com/...``. Manufacturer CDN keys that
    ``rewrite_media_url`` drops (HTTP 403 with no live sibling, the set in
    ``data/manufacturer_cdn_unreachable.json``) are omitted instead of
    being published. An ``http://`` image is upgraded to ``https://``.
    """
    raw = str(url or "").strip()
    if not raw:
        return None
    rewritten = rewrite_media_url(raw)
    if not rewritten:
        return None
    if rewritten.startswith("//"):
        rewritten = "https:" + rewritten
    elif rewritten.startswith("/"):
        rewritten = _base() + rewritten
    elif rewritten.startswith("http://"):
        parts = urlsplit(rewritten)
        rewritten = urlunsplit(("https", parts.netloc, parts.path, parts.query, parts.fragment))
    if not rewritten.startswith("https://"):
        return None
    return rewritten


# HTML-tag verification is runtime configuration. Do not hardcode or invent a
# token. GOOGLE_SITE_VERIFICATION fills google-site-verification;
# BING_SITE_VERIFICATION fills msvalidate.01. Unset, blank, placeholder, and
# unsafe values emit no tag.
_SITE_VERIFICATION_METAS = (
    ("GOOGLE_SITE_VERIFICATION", "google-site-verification"),
    ("BING_SITE_VERIFICATION", "msvalidate.01"),
)
_VERIFICATION_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{8,200}$")
_VERIFICATION_PLACEHOLDER_RE = re.compile(
    r"TODO|PLACEHOLDER|CHANGEME|REPLACE_ME",
    re.IGNORECASE,
)


def _site_verification_token(env_name: str) -> str | None:
    raw = (os.environ.get(env_name) or "").strip()
    if not raw or _VERIFICATION_PLACEHOLDER_RE.search(raw):
        return None
    if not _VERIFICATION_TOKEN_RE.fullmatch(raw):
        return None
    return raw


def _site_verification_meta_tags() -> list[str]:
    tags = []
    for env_name, meta_name in _SITE_VERIFICATION_METAS:
        token = _site_verification_token(env_name)
        if not token:
            continue
        tags.append(f'<meta name="{meta_name}" content="{html.escape(token, quote=True)}" />')
    return tags


def _head_block(
    title,
    description,
    canonical_url,
    og_image=None,
    jsonld=None,
    noindex=False,
    preload_image=None,
    og_image_alt=None,
    include_analytics=None,
):
    e = html.escape
    parts = [
        f"<title>{e(title)}</title>",
        f'<meta name="description" content="{e(description)}" />',
        *_site_verification_meta_tags(),
    ]
    if noindex:
        parts.append('<meta name="robots" content="noindex" />')
    else:
        parts.append('<meta name="robots" content="index,follow" />')
        parts.append(f'<link rel="canonical" href="{e(canonical_url)}" />')
        if preload_image:
            # Preload the file once. Width query params are not honored by the
            # image host, and a fake srcset makes the browser fetch it again.
            parts.append(
                '<link rel="preload" as="image" '
                f'href="{e(preload_image)}" fetchpriority="high" />'
            )
        parts.extend(
            [
                f'<meta property="og:title" content="{e(title)}" />',
                f'<meta property="og:description" content="{e(description)}" />',
                f'<meta property="og:url" content="{e(canonical_url)}" />',
                '<meta property="og:type" content="website" />',
                '<meta property="og:locale" content="en_US" />',
                f'<meta property="og:site_name" content="{e(business_name())}" />',
                '<meta name="twitter:card" content="summary_large_image" />',
                f'<meta name="twitter:title" content="{e(title)}" />',
                f'<meta name="twitter:description" content="{e(description)}" />',
            ]
        )
        if og_image is not None:
            og_image = _public_share_image(og_image)
        if og_image is None:
            og_image = _default_og_image()
        if og_image:
            parts.append(f'<meta property="og:image" content="{e(og_image)}" />')
            parts.append(f'<meta name="twitter:image" content="{e(og_image)}" />')
            if og_image_alt:
                parts.append(f'<meta property="og:image:alt" content="{e(og_image_alt)}" />')
    for block in jsonld or []:
        # Escape "<" so crawled values containing "</script>" cannot break
        # out of the JSON-LD block (< is valid JSON, inert in HTML).
        payload = json.dumps(block, ensure_ascii=False).replace("<", "\\u003c")
        parts.append('<script type="application/ld+json">' + payload + "</script>")
    # Analytics/ad pixels: indexable pages, plus an explicit conversion page.
    # noindex admin/CRM/404 surfaces stay dark.
    emit_analytics = (not noindex) if include_analytics is None else include_analytics
    if emit_analytics:
        snippet = _analytics_head()
        if snippet:
            parts.append(snippet)
    return "\n    ".join(parts)


def _storefront_links(current_path: str) -> str:
    """Real links among the home page, inventory, listings' neighbors, and cities.

    City names come from config.yaml area_served. The current page is named,
    not linked to itself.
    """
    e = html.escape
    parts = []
    if current_path != "/":
        parts.append('<a href="/">Home</a>')
    if current_path != "/inventory":
        parts.append('<a href="/inventory">All homes</a>')
    if current_path != "/locations":
        parts.append('<a href="/locations">Locations</a>')
    else:
        parts.append('<span aria-current="page">Locations</span>')
    for path, city in _city_pages().items():
        label = f"Homes in {city}, TX"
        if path == current_path:
            parts.append(f'<span aria-current="page">{e(label)}</span>')
        else:
            parts.append(f'<a href="{e(path)}">{e(label)}</a>')
    return (
        '<nav aria-label="Home, inventory, and areas we serve"><p>'
        + " · ".join(parts)
        + "</p></nav>"
    )


def _crawlable_inventory_block(*, hub: bool = False) -> str:
    """Semantic HTML (replaced by React on mount) so non-JS crawlers see
    the inventory and have <a href> paths to every detail page.

    ``hub=True`` is the /inventory catalog. The homepage keeps its own
    heading so the two URLs are not copies of each other.
    """
    e = html.escape
    reg = _registry()
    items = []
    for route_key, home in list(reg["detail_by_route"].items()):
        path = reg["detail_path_by_route"][route_key]
        label = home.get("model_name") or "Manufactured home"
        extra = _crawlable_link_extra(home)
        items.append(
            f'<li><a href="{e(path)}">{e(label)}</a>{" — " + e(extra) if extra else ""}</li>'
        )
    seen_listing_paths = {reg["detail_path_by_route"].get(key) for key in reg["detail_by_route"]}
    for home in reg["homes"]:
        path = listing_path(home)
        if not path or path in seen_listing_paths:
            continue
        seen_listing_paths.add(path)
        label = home.get("model_name") or "Manufactured home"
        extra = _crawlable_link_extra(home)
        items.append(
            f'<li><a href="{e(path)}">{e(label)}</a>{" — " + e(extra) if extra else ""}</li>'
        )
    if hub:
        heading = f"Home Inventory in {e(_CITY_STATE)}"
        intro = (
            f"<p>Current manufactured and mobile home inventory at {e(business_name())} "
            f"in {e(_CITY_STATE)}. Listed homes, pre-owned homes, and orderable floorplans "
            f"are linked below. Confirm current price and availability with our team.</p>"
        )
        current = "/inventory"
    else:
        heading = f"Manufactured and Mobile Homes for Sale in {e(_CITY_STATE)}"
        intro = (
            f"<p>{e(business_name())}, {e(business_address())}. "
            f"{e(business_phone())}. {e(business_hours())}.</p>"
        )
        current = "/"
    return (
        f"<h1>{heading}</h1>"
        f"{intro}"
        '<p>Browse by home type: <a href="/single-wide">Single Wide Homes</a> · '
        '<a href="/double-wide">Double Wide Homes</a></p>'
        f"{_storefront_links(current)}"
        f"<ul>{''.join(items)}</ul>"
    )


def _home_matches_classification(home: dict, classification: str | None) -> bool:
    if not classification:
        return True
    return normalize_inventory_classification(
        home.get("classification")
    ) == normalize_inventory_classification(classification)


def _category_homes(category: dict, registry: dict | None = None) -> list[dict]:
    reg = registry or _registry()
    return [
        home
        for home in reg["homes"]
        if _home_matches_classification(home, category["classification"])
    ]


def _crawlable_category_recovery_block(category: dict, *, outage: bool) -> str:
    e = html.escape
    if outage:
        heading = "Inventory is temporarily unavailable"
        message = "Please browse all homes again shortly or contact our team for current options."
    else:
        heading = f"No {category['classification'].lower()} homes are listed right now"
        message = "Browse all homes or contact our team about upcoming and orderable options."
    return (
        f"<h1>{e(heading)}</h1><p>{e(message)}</p>"
        '<p><a href="/inventory">Browse all homes</a> · '
        '<a href="/contact">Contact us</a></p>'
    )


def _crawlable_category_block(category: dict) -> str:
    """Server-render a category-specific link graph for non-JS crawlers."""
    e = html.escape
    reg = _registry()
    classification = category["classification"]
    items = []
    for home in _category_homes(category, reg):
        route_key = _detail_route_key(_legacy_path(home.get("detail_url")))
        path = (
            reg["detail_path_by_route"].get(route_key)
            if route_key and reg["detail_by_route"].get(route_key) is home
            else listing_path(home)
        )
        label = home.get("model_name") or f"{classification} manufactured home"
        extra = _crawlable_link_extra(home)
        item_label = f'<a href="{e(path)}">{e(label)}</a>' if path else e(label)
        items.append(f'<li>{item_label}{" — " + e(extra) if extra else ""}</li>')

    return (
        f"<h1>{e(category['heading'])} in {e(_CITY_STATE)}</h1>"
        f"<p>Browse {e(classification.lower())} listed homes plus orderable floorplans from "
        f"{e(business_name())}. Confirm current price and availability before planning a visit.</p>"
        f"<ul>{''.join(items)}</ul>"
        f'<p><a href="/inventory">Browse all manufactured homes</a> · '
        f'<a href="/appointments">Book a showroom visit</a> · '
        f'<a href="tel:{e(business_phone())}">Call {e(business_phone())}</a></p>'
        f"{_storefront_links(_category_path(category))}"
        f"<p>{e(business_name())} · {e(business_address())} · {e(business_hours())}</p>"
    )


def _public_home_path(home: dict) -> str:
    return listing_path(home) or _legacy_path(home.get("detail_url")) or "/inventory"


def _category_path(category: dict) -> str:
    for path, item in HOME_CATEGORY_PAGES.items():
        if item["heading"] == category.get("heading"):
            return path
    return "/inventory"


def _crawlable_detail_block(home: dict) -> str:
    e = html.escape
    specs = home.get("specs") or {}
    rows = [f"<li>{label}: {e(value)}</li>" for label, value in _public_fact_rows(specs)]
    manufacturer = _public_manufacturer(home.get("manufacturer"))
    if manufacturer:
        rows.append(f"<li>Manufacturer: {e(manufacturer)}</li>")
    rows.append(_price_list_item(home))
    description = home.get("description") or ""
    return (
        f"<h1>{e(home.get('model_name') or 'Manufactured Home')}</h1>"
        f"<p>{e(str(description)[:500])}</p>"
        f"<ul>{''.join(rows)}</ul>"
        f'<p><a href="/inventory">All homes for sale at {e(business_name())}</a>. '
        f"{e(business_address())}. {e(business_phone())}.</p>"
        f"{_storefront_links(_public_home_path(home))}"
    )


def _listing_image_alt(
    home: dict, url: str, index: int, total: int, *, floorplan: bool = False
) -> str:
    """Alt text for one listing photo. Filename subjects are used only when
    the file already names the view (ext, kit, kitchen, ...)."""
    name = str(home.get("model_name") or "Manufactured home").strip() or "Manufactured home"
    if floorplan:
        return f"Floor plan for {name}"
    subject = listing_photo_subject(url)
    if subject and total > 1:
        photo = f"{subject} photo {index}"
    elif subject:
        photo = f"{subject} photo"
    elif total > 1:
        photo = f"manufactured home photo {index}"
    else:
        photo = "manufactured home"
    return f"{name} — {photo} at {business_name()} in {_CITY_STATE}"


def _listing_display_price(home: dict) -> str:
    """Public price label. Blank and $0 stay Call for Price.

    The visible display_price field decides this. A hidden price_value is
    never promoted into the label.
    """
    visible = str(home.get("display_price") or "").strip()
    if _is_call_for_price_label(visible):
        return "Call for Price"
    shown = _visible_dollar_amount(visible)
    if shown is not None and not _is_finite_positive(shown):
        return "Call for Price"
    compact = re.sub(r"[\s$,]", "", visible)
    if re.fullmatch(r"0+(?:\.0+)?", compact):
        return "Call for Price"
    return visible


# Same caps as PUBLIC_ROUTES. City and state drop first, then a trailing stock
# code, then a long series banner. A name that still does not fit is cut on a
# word boundary so the brand stays whole.
_LISTING_TITLE_LIMIT = 60
_LISTING_DESCRIPTION_LIMIT = 155
_ELLIPSIS = "…"
_CLIP_TRAILING = " -–—/|,;:"


def _collapse_ws(value: object) -> str:
    return " ".join(str(value or "").split())


def _clip_on_word(value: object, limit: int) -> str:
    """Fit text to limit. A cut keeps a whole word and ends with an ellipsis."""
    text = _collapse_ws(value)
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    if limit == 1:
        return _ELLIPSIS
    budget = limit - len(_ELLIPSIS)
    cut = text[:budget].rstrip()
    space = cut.rfind(" ")
    if space >= max(8, budget // 2):
        cut = cut[:space]
    cut = cut.rstrip(_CLIP_TRAILING)
    if not cut:
        cut = text[:budget].rstrip(_CLIP_TRAILING) or text[:budget]
    return cut + _ELLIPSIS


def _listing_model_label(model_name: object, *, fallback: str) -> str:
    return _collapse_ws(model_name) or fallback


def _without_trailing_codes(text: str) -> str | None:
    """Drop a trailing stock/serial token. Leave the name alone when there is none."""
    words = _collapse_ws(text).split()
    changed = False
    while len(words) > 1 and any(ch.isdigit() for ch in words[-1]):
        words.pop()
        changed = True
    if not changed:
        return None
    return " ".join(words).rstrip(_CLIP_TRAILING)


def _fit_listing_name(name: str, limit: int) -> str:
    """Shorten a model name that does not fit beside the brand.

    A trailing stock code goes first, then a long series banner. What is left
    is cut on a word boundary.
    """
    name = _collapse_ws(name)
    if len(name) <= limit:
        return name
    trimmed = _without_trailing_codes(name)
    if trimmed and len(trimmed) <= limit:
        return trimmed
    source = trimmed or name
    if "/" in source:
        segment = source.split("/")[-1].strip().rstrip(_CLIP_TRAILING)
        if segment and len(segment) <= limit:
            return segment
    return _clip_on_word(source, limit)


def _listing_document_title(model_name: object) -> str:
    """Title for one home: model name, then brand, then city."""
    name = _listing_model_label(model_name, fallback="Manufactured Home")
    brand = business_name()
    with_place = f"{name} — {brand}, {_CITY_STATE}"
    if len(with_place) <= _LISTING_TITLE_LIMIT:
        return with_place
    suffix = f" — {brand}"
    if len(suffix) < _LISTING_TITLE_LIMIT and len(name) + len(suffix) <= _LISTING_TITLE_LIMIT:
        return name + suffix
    if len(suffix) >= _LISTING_TITLE_LIMIT:
        return _clip_on_word(name + suffix, _LISTING_TITLE_LIMIT)
    return _fit_listing_name(name, _LISTING_TITLE_LIMIT - len(suffix)) + suffix


def _listing_spec_bits(home: dict) -> list[str]:
    specs = home.get("specs") or {}
    candidates = (
        _spec_count_phrase(specs.get("beds"), "bed"),
        _spec_count_phrase(specs.get("baths"), "bath"),
        str(specs.get("dimensions") or "").strip() or None,
        _public_manufacturer(home.get("manufacturer")) or None,
        _listing_display_price(home),
    )
    return [str(bit).strip() for bit in candidates if bit and str(bit).strip()]


def _unpriced_meta_description(name: str, bits: list[str]) -> str:
    """Meta description for a listing with no posted dollar amount.

    Specs stay only when they still fit beside the call, visit, or
    appointment sentence. The sentence does not invent a price.
    """
    specs = [bit for bit in bits if not _is_call_for_price_label(bit)]
    tail = (
        f"Price by phone, a showroom visit, or an appointment at {business_name()}. "
        f"Call {business_phone()}."
    )
    while True:
        spec = f" ({', '.join(specs)})" if specs else ""
        description = f"{name}{spec}. {tail}"
        if len(description) <= _LISTING_DESCRIPTION_LIMIT:
            return description
        if not specs:
            break
        specs.pop()
    bare = f"{name}. {tail}"
    if len(bare) <= _LISTING_DESCRIPTION_LIMIT:
        return bare
    room = _LISTING_DESCRIPTION_LIMIT - len(tail) - 2
    if room < 1:
        return _clip_on_word(bare, _LISTING_DESCRIPTION_LIMIT)
    return f"{_clip_on_word(name, room)}. {tail}"


def _listing_meta_description(model_name: object, bits, *, for_sale: bool = False) -> str:
    """Existing listing sentence, with spec bits dropped from the end to fit."""
    name = _listing_model_label(model_name, fallback="Manufactured home")
    kept = [str(bit).strip() for bit in bits if bit and str(bit).strip()]
    if any(_is_call_for_price_label(bit) for bit in kept):
        return _unpriced_meta_description(name, kept)
    relation = "for sale at" if for_sale else "at"
    tail = f"{relation} {business_name()} in {_CITY_STATE}. Call {business_phone()}."
    while kept:
        description = f"{name} ({', '.join(kept)}) {tail}"
        if len(description) <= _LISTING_DESCRIPTION_LIMIT:
            return description
        kept.pop()
    bare = f"{name} {tail}"
    if len(bare) <= _LISTING_DESCRIPTION_LIMIT:
        return bare
    room = _LISTING_DESCRIPTION_LIMIT - len(tail) - 1
    if room < 1:
        return _clip_on_word(bare, _LISTING_DESCRIPTION_LIMIT)
    return f"{_clip_on_word(name, room)} {tail}"


def _price_list_item(home: dict) -> str:
    """Crawlable price line. Unpriced homes say how to get the price.

    The line names the real showroom phone, the showroom address, and an
    appointment. It does not invent a dollar amount.
    """
    e = html.escape
    label = _listing_display_price(home)
    if label == "Call for Price":
        return (
            "<li>Price: Call for Price. No dollar amount is posted for this home. "
            "The total depends on the options, delivery distance, and site setup. "
            f'<a href="{e(_tel_href())}">Call {e(business_phone())}</a>, '
            f'<a href="{e(_sms_href(home))}">text {e(business_phone())}</a>, '
            f"visit the showroom at {e(business_address())}, or "
            '<a href="/appointments">book an appointment</a>.</li>'
        )
    return f"<li>Price: {e(label)}</li>"


def _positive_spec_number(value: object) -> int | float | None:
    """A finite spec count, or None when the field is blank or not numeric."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int | float):
        number = float(value)
    else:
        match = re.search(r"\d+(?:\.\d+)?", str(value))
        if not match:
            return None
        number = float(match.group(0))
    if not math.isfinite(number) or number <= 0:
        return None
    if number.is_integer():
        return int(number)
    return number


def _unpriced_listing_jsonld(home: dict, canonical_url: str) -> dict | None:
    """ItemPage for a listing that has no public price.

    Product rich results require an Offer, and an Offer requires a real
    price. This describes the floor plan and how to ask for the price.
    It never includes an Offer or a dollar amount.
    """
    if _shown_offer_price(home) is not None:
        return None
    specs = home.get("specs") or {}
    name = str(home.get("model_name") or "Manufactured Home")
    explanation = (
        "No dollar amount is posted for this home. The total depends on the options, "
        "delivery distance, and site setup. Call, visit the showroom, or book an appointment."
    )
    about: dict = {
        "@type": "FloorPlan",
        "name": name,
        "description": explanation,
        "url": canonical_url,
    }
    beds = _positive_spec_number(specs.get("beds"))
    baths = _positive_spec_number(specs.get("baths"))
    sqft_raw = specs.get("sqft") if specs.get("sqft") is not None else specs.get("sq_ft")
    sqft = _positive_spec_number(sqft_raw)
    if beds is not None:
        about["numberOfBedrooms"] = beds
    if baths is not None:
        about["numberOfBathroomsTotal"] = baths
    if sqft is not None:
        about["floorSize"] = {
            "@type": "QuantitativeValue",
            "value": sqft,
            "unitCode": "FTK",
            "unitText": "sq ft",
        }
    image = _public_share_image(_first_image(home))
    if image:
        about["image"] = image
    return {
        "@context": "https://schema.org",
        "@type": "ItemPage",
        "name": name,
        "description": explanation,
        "url": canonical_url,
        "about": about,
        "mainEntity": {
            "@type": "ContactPoint",
            "telephone": business_phone(),
            "contactType": "sales",
            "url": _base() + "/contact",
        },
        "potentialAction": {
            "@type": "ReserveAction",
            "name": "Book a showroom visit",
            "target": _base() + "/appointments",
        },
    }


def _listing_product_jsonld(home: dict, canonical_url: str) -> dict | None:
    """Product JSON-LD for /homes/ pages. Never invents a price.

    Google requires Product rich results to carry offers/review/aggregateRating;
    "Call for Price" homes have no offer, so they get no Product markup at all
    (Search Console "Either offers, review, or aggregateRating" error, Oct 11).
    """
    priced = _product_jsonld(home, canonical_url)
    if not priced:
        return None
    images = listing_page_images(home)
    if images:
        priced["image"] = images[0]
    return priced


def _crawlable_home_listing_block(home: dict) -> str:
    e = html.escape
    specs = home.get("specs") or {}
    rows = []
    identifier = stock_id(home)
    if identifier:
        rows.append(f"<li>Stock #{e(identifier)}</li>")
    rows.extend(f"<li>{label}: {e(value)}</li>" for label, value in _public_fact_rows(specs))
    manufacturer = _public_manufacturer(home.get("manufacturer"))
    if manufacturer:
        rows.append(f"<li>Manufacturer: {e(manufacturer)}</li>")
    rows.append(_price_list_item(home))
    images = listing_page_images(home)
    plan_urls = {
        str(home.get("floorplan_url") or "").strip(),
        str(home.get("floor_plan_url") or "").strip(),
        *[str(u).strip() for u in (home.get("floorplan_urls") or []) if u],
    }
    figures = []
    for index, url in enumerate(images, start=1):
        is_plan = url in plan_urls or (
            len(images) == 1 and not any(item not in plan_urls for item in images)
        )
        alt = _listing_image_alt(home, url, index, len(images), floorplan=is_plan)
        # Gallery files are not the LCP element. Low priority keeps them from
        # sharing the phone's first bytes with the hero preload.
        img = (
            f'<img src="{e(url)}" alt="{e(alt)}" loading="lazy" '
            'fetchpriority="low" decoding="async" width="640" height="480" />'
        )
        if is_plan:
            figures.append(f"<figure>{img}<figcaption>Floor plan</figcaption></figure>")
        else:
            figures.append(img)
    description = home.get("description") or (
        f"{home.get('model_name') or 'Manufactured home'} at {business_name()} in {_CITY_STATE}."
    )
    return (
        f"<article>"
        f"<h1>{e(home.get('model_name') or 'Manufactured Home')}</h1>"
        f"<p>{e(str(description)[:500])}</p>"
        f"{''.join(figures)}"
        f"<ul>{''.join(rows)}</ul>"
        f'<p><a href="{e(_tel_href())}">Call {e(business_phone())}</a>'
        f' · <a href="{e(_sms_href(home))}">Text {e(business_phone())}</a>'
        f' · <a href="/financing">Ask about financing</a></p>'
        f'<p><a href="/">Home</a> · '
        f'<a href="/inventory">All homes for sale at {e(business_name())}</a>. '
        f"{e(business_address())}. {e(business_phone())}.</p>"
        f"{_storefront_links(_public_home_path(home))}"
        f"</article>"
    )


def _crawlable_home_gone_block() -> str:
    e = html.escape
    return (
        f"<h1>This home is no longer listed</h1>"
        f"<p>The manufactured home you requested is sold or has been removed from "
        f"{e(business_name())} inventory.</p>"
        f'<p><a href="/inventory">Browse current homes for sale</a> · '
        f'<a href="/contact">Contact us</a></p>'
    )


def _crawlable_thank_you_block() -> str:
    """Real thank-you document for non-JS clients. The conversion fires in the SPA."""
    e = html.escape
    return (
        "<main>"
        "<h1>Thank you</h1>"
        f"<p>We received your request. {e(business_name())} will follow up.</p>"
        f'<p><a href="{e(_tel_href())}">Call {e(business_phone())}</a>'
        ' · <a href="/inventory">Browse homes</a>'
        ' · <a href="/contact">Contact</a></p>'
        "</main>"
    )


def _crawlable_contact_block() -> str:
    # Server-rendered NAP + h1 so /contact is not an empty page to non-JS crawlers
    # (the strongest local-relevance/NAP signal on the site).
    e = html.escape
    email = (get_business() or {}).get("email", "")
    maps = "https://www.google.com/maps/search/?api=1&query=" + quote_plus(
        f"{business_name()} {business_address()}"
    )
    return (
        f"<h1>Contact {e(business_name())} — {e(_CITY_STATE)}</h1>"
        f"<p>{e(business_name())} is a manufactured &amp; mobile home dealership in "
        f"{e(_CITY_STATE)}. Call, text, or visit our showroom.</p>"
        "<ul>"
        f"<li>Address: {e(business_address())}</li>"
        f'<li>Phone: <a href="tel:{e(business_phone())}">{e(business_phone())}</a></li>'
        + (f'<li>Email: <a href="mailto:{e(email)}">{e(email)}</a></li>' if email else "")
        + f"<li>Hours: {e(business_hours())}</li>"
        "</ul>"
        f'<p><a href="{e(maps)}">Get directions</a></p>'
    )


def _crawlable_appointments_block() -> str:
    e = html.escape
    return (
        f"<h1>Book a Showroom Visit at {e(business_name())}</h1>"
        f"<p>Schedule a visit to tour manufactured &amp; mobile homes in person at "
        f"{e(business_name())} in {e(_CITY_STATE)}.</p>"
        "<ul>"
        f"<li>Showroom: {e(business_address())}</li>"
        f'<li>Phone: <a href="tel:{e(business_phone())}">{e(business_phone())}</a></li>'
        f"<li>Hours: {e(business_hours())}</li>"
        "</ul>"
    )


def _crawlable_about_block() -> str:
    e = html.escape
    license_no = business_license()
    license_line = (
        f"<p>{e(business_name())} is a licensed Texas retailer (License #{e(license_no)}). "
        "Manufactured housing in Texas is regulated by the Texas Department of Housing "
        "and Community Affairs (TDHCA).</p>"
        if license_no
        else ""
    )
    legal = business_legal_name()
    legal_line = f"<p>The legal name is {e(legal)}.</p>" if legal else ""
    return (
        f"<h1>About {e(business_name())}</h1>"
        f"<p>{e(business_name())} is a manufactured and mobile home dealership "
        f"in {e(_CITY_STATE)}. The showroom is at {e(business_address())}. "
        f"Hours: {e(business_hours())}.</p>"
        f"{legal_line}"
        f"{license_line}"
        "<ul>"
        f"<li>{e(_FINANCING_LINE)}</li>"
        f"<li>{e(_DELIVERY_LINE)}</li>"
        f"<li>{e(_WARRANTY_LINE)}</li>"
        "</ul>"
        f'<p>Phone: <a href="tel:{e(business_phone())}">{e(business_phone())}</a></p>'
        '<p><a href="/inventory">Browse homes for sale</a> · <a href="/contact">Contact us</a></p>'
    )


def _crawlable_financing_block() -> str:
    e = html.escape
    return (
        f"<h1>Manufactured Home Financing in {e(_CITY_STATE)}</h1>"
        f"<p>{e(_FINANCING_LINE)}</p>"
        "<p>Exact requirements vary by lender. Financing paperwork is handled in person "
        "or through a secure lender portal.</p>"
        f'<p>Call <a href="tel:{e(business_phone())}">{e(business_phone())}</a> or '
        '<a href="/appointments">book a showroom visit</a>.</p>'
    )


def _faq_pairs() -> list[tuple[str, str]]:
    """Visible FAQ copy. JSON-LD answers are these same strings."""
    towns = ", ".join(get_business().get("area_served") or [])
    return [
        (
            "What's the difference between a manufactured home, a mobile home, and a modular home?",
            '"Mobile home" is the older term for factory-built homes made before June 15, 1976. '
            "Homes built after that date to the federal HUD Code are called manufactured homes. "
            "They meet national standards for construction, strength, energy efficiency, and fire safety. "
            "Modular homes are also factory-built but assembled to local or state building codes, like a site-built home. "
            f"{business_name()} sells manufactured homes in single-section and multi-section floor plans, "
            "including listed homes and orderable floorplans.",
        ),
        (
            'Why do the listings say "Call for Price"?',
            "Listings say Call for Price when no dollar amount is posted online. "
            "The total depends on the options, delivery distance, and site setup for that home. "
            f"Call or text {business_phone()}, visit the showroom at {business_address()} "
            f"during posted showroom hours ({business_hours()}), or book an appointment. "
            "The website does not fill in a guessed price.",
        ),
        (
            "How does financing work for a manufactured home?",
            _FINANCING_LINE,
        ),
        (
            "Do I need land to buy a home from you?",
            "Ask our team whether a home can go on land you own, family land, or a leased lot.",
        ),
        (
            "What does delivery and setup include?",
            _DELIVERY_LINE,
        ),
        (
            "What areas do you serve / deliver to?",
            f"{business_name()} is located at {business_address()}. Town pages cover {towns}. {_DELIVERY_LINE}",
        ),
        (
            "What warranty comes with a new manufactured home?",
            _WARRANTY_LINE,
        ),
        (
            "How long does the whole process take?",
            "Ask our team for a timeline for the home you are considering.",
        ),
        (
            "Can I tour homes in person?",
            "Yes. Visit the Huffman showroom during posted showroom hours, or book a showroom visit. "
            "Some listings include photos and 3D tours.",
        ),
        (
            "How do I get started?",
            f"Call or text {business_phone()}, request a price quote on any home, or book a showroom visit.",
        ),
    ]


def _faqpage_jsonld() -> dict:
    """FAQPage structured data for /faq.

    The questions and answers match the visible FAQ copy so the schema reflects
    page-visible Q&A.
    """
    return {
        "@context": "https://schema.org",
        "@type": "FAQPage",
        "mainEntity": [
            {
                "@type": "Question",
                "name": question,
                "acceptedAnswer": {"@type": "Answer", "text": answer},
            }
            for question, answer in _faq_pairs()
        ],
    }


def _crawlable_chat_block() -> str:
    """Visible heading for /chat. The React page repeats the same h1."""
    e = html.escape
    return (
        "<h1>Chat with Tex</h1>"
        f"<p>Ask Tex, the {e(business_name())} assistant, about manufactured homes, "
        f"pricing, and availability in {e(_CITY_STATE)}. "
        "Prices on this site stay Call for Price until the team confirms the total. "
        f'Call <a href="{e(_tel_href())}">{e(business_phone())}</a>, '
        f"visit the showroom at {e(business_address())}, or "
        '<a href="/appointments">book an appointment</a>.</p>'
    )


def _crawlable_faq_block() -> str:
    e = html.escape
    items = "".join(
        f"<li><h3>{e(question)}</h3><p>{e(answer)}</p></li>" for question, answer in _faq_pairs()
    )
    return (
        f"<h1>Frequently Asked Questions</h1>"
        f"<p>Answers about manufactured homes, financing, delivery, warranty, and buying from "
        f"{e(business_name())} in {e(_CITY_STATE)}.</p>"
        f"<ul>{items}</ul>"
        f'<p>Call <a href="tel:{e(business_phone())}">{e(business_phone())}</a> or '
        '<a href="/contact">contact us</a> for more help.</p>'
    )


def _crawlable_warranty_block() -> str:
    e = html.escape
    return (
        f"<h1>Warranty &amp; Service</h1>"
        f"<p>{e(_WARRANTY_LINE)} {e(business_name())} can walk through the paperwork "
        f"for the home you are considering.</p>"
        "<p>If you smell gas, see electrical sparking or burning, have an active fire, or your "
        "carbon monoxide alarm is sounding, get everyone out and call 911 or your gas or utility "
        "provider first.</p>"
        f'<p>For warranty questions, call <a href="tel:{e(business_phone())}">{e(business_phone())}</a>.</p>'
    )


def _crawlable_delivery_block() -> str:
    e = html.escape
    towns = ", ".join(get_business().get("area_served") or [])
    return (
        f"<h1>Delivery &amp; Setup</h1>"
        f"<p>{e(_DELIVERY_LINE)} {e(business_name())} can talk through transport, placement, and "
        f"site preparation for a specific address.</p>"
        f"<p>The showroom is at {e(business_address())}. Town pages cover {e(towns)}.</p>"
        f"<p>{e(_DELIVERY_LINE)}</p>"
        f'<p>Call <a href="tel:{e(business_phone())}">{e(business_phone())}</a>. '
        f"Hours: {e(business_hours())}.</p>"
    )


def _breadcrumb_jsonld(name: str, canonical_url: str) -> dict:
    b = _base()
    return _breadcrumb_trail(
        [
            ("Home", b + "/"),
            ("Inventory", b + "/inventory"),
            (name, canonical_url),
        ]
    )


def _inventory_itemlist_jsonld(limit: int = 25, classification: str | None = None) -> dict | None:
    """ItemList of homes for the listing pages — a carousel/list rich-result
    candidate for "manufactured homes in <city>" queries. Each item is only
    position + url + name; no price/rating (homes are "Call for Price", so a
    priced ListItem would fabricate data Google penalizes)."""
    reg = _registry()
    base = _base()
    elements = []
    for route_key, home in list(reg["detail_by_route"].items()):
        if not _home_matches_classification(home, classification):
            continue
        path = reg["detail_path_by_route"].get(route_key)
        if not path:
            continue
        elements.append(
            {
                "@type": "ListItem",
                "position": len(elements) + 1,
                "url": base + path,
                "name": home.get("model_name") or "Manufactured home",
            }
        )
        if len(elements) >= limit:
            break
    if len(elements) < limit:
        seen_urls = {item["url"] for item in elements}
        for home in reg["homes"]:
            if not _home_matches_classification(home, classification):
                continue
            path = listing_path(home)
            if not path:
                continue
            url = base + path
            if url in seen_urls:
                continue
            elements.append(
                {
                    "@type": "ListItem",
                    "position": len(elements) + 1,
                    "url": url,
                    "name": home.get("model_name") or "Manufactured home",
                }
            )
            seen_urls.add(url)
            if len(elements) >= limit:
                break
    if not elements:
        return None
    return {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "itemListElement": elements,
    }


# Fixed by img#tho-lcp in the public stylesheet (CSP blocks style attributes).
# Out of flow, so React can replace the crawlable copy without moving it.
_LCP_IMG = (
    '<img id="tho-lcp" class="tho-lcp" alt="" aria-hidden="true" '
    f'src="{LCP_IMAGE_PATH}" fetchpriority="high" '
    'width="720" height="480" />'
)


def _crawlable_site_footer() -> str:
    """Telephone and legal links in the initial HTML, on every page.

    The React footer renders the same links after JavaScript runs. Crawlers
    that do not execute JavaScript only see this block.
    """
    e = html.escape
    return (
        "<footer>"
        f'<p><a href="{e(_tel_href())}">Call {e(business_phone())}</a></p>'
        '<nav aria-label="Privacy and terms">'
        '<a href="/privacy">Privacy Policy</a>'
        " · "
        '<a href="/terms">Terms of Use</a>'
        "</nav>"
        "</footer>"
    )


def _inject(
    shell: str,
    head_block: str,
    body_block: str | None,
    *,
    paint_lcp: bool = False,
) -> str:
    out = _TITLE_RE.sub("", shell, count=1)
    out = _DESC_RE.sub("", out, count=1)
    out = out.replace("</head>", f"    {head_block}\n  </head>", 1)
    block = (_LCP_IMG if paint_lcp else "") + (body_block or "") + _crawlable_site_footer()
    out = out.replace('<div id="root">', f'<div id="root">{block}', 1)
    # vite shells emit `<div id="root"></div>`; handle both spellings
    if block not in out:
        out = out.replace('<div id="root"></div>', f'<div id="root">{block}</div>', 1)
    return out


def _city_slug(city: str) -> str:
    return city.strip().lower().replace(" ", "-").replace(".", "")


def _city_pages() -> dict[str, str]:
    """Map /manufactured-homes-in-{slug}-tx -> City for each served city
    (config.yaml business.area_served) — local-SEO landing pages."""
    return {
        f"/manufactured-homes-in-{_city_slug(c)}-tx": c
        for c in ((get_business() or {}).get("area_served") or [])
    }


_CITY_FACTS_PATH = (
    Path(__file__).resolve().parent / "frontend" / "src" / "content" / "cityLocalFacts.json"
)
_city_facts_cache: dict | None = None
# Identity marks a failed read of cityLocalFacts.json. Do not mutate.
_CITY_FACTS_FAILED: dict = {}
_CITY_LASTMOD_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_INTERNAL_LINK_RE = re.compile(r"\[([^\]\n]+)\]\((/[^)\s]+)\)")


def _load_city_facts() -> dict | None:
    """Read town-page copy. None means the file is missing or invalid."""
    try:
        loaded = json.loads(_CITY_FACTS_PATH.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        logger.warning(
            f"SEO city facts: could not read {_CITY_FACTS_PATH}; "
            f"rendering without the local section: {exc}"
        )
        return None
    if not isinstance(loaded, dict):
        logger.warning(
            f"SEO city facts: {_CITY_FACTS_PATH} did not contain an object; "
            "rendering without the local section"
        )
        return None
    return loaded


def _city_copy() -> dict:
    """Town-page copy. A failed read is cached so later requests still render."""
    global _city_facts_cache
    if _city_facts_cache is None:
        loaded = _load_city_facts()
        _city_facts_cache = loaded if loaded is not None else _CITY_FACTS_FAILED
    return _city_facts_cache


def _city_content_lastmod() -> str | None:
    """Sitemap lastmod for town pages and /locations.

    The date is content_lastmod in cityLocalFacts.json, beside the copy it
    dates. A missing file or a bad date omits lastmod instead of keeping a
    second hardcoded date that can drift from the copy.
    """
    copy = _city_copy()
    if copy is _CITY_FACTS_FAILED:
        return None
    raw = copy.get("content_lastmod")
    text = raw.strip() if isinstance(raw, str) else ""
    if _CITY_LASTMOD_RE.fullmatch(text):
        try:
            date.fromisoformat(text)
        except ValueError:
            text = ""
        else:
            return text
    logger.warning(
        "SEO city facts: content_lastmod is missing or invalid; omitting city sitemap lastmod"
    )
    return None


def _paragraph_with_links(text: str) -> str:
    """Turn [label](/path) marks into anchors. Only same-site paths are linked."""
    e = html.escape
    parts: list[str] = []
    pos = 0
    for match in _INTERNAL_LINK_RE.finditer(text):
        parts.append(e(text[pos : match.start()]))
        label, href = match.group(1), match.group(2)
        if href.startswith("//") or any(char in href for char in "\"'<>"):
            parts.append(e(match.group(0)))
        else:
            parts.append(f'<a href="{e(href)}">{e(label)}</a>')
        pos = match.end()
    parts.append(e(text[pos:]))
    return "<p>" + "".join(parts) + "</p>"


def _breadcrumb_nav(items: list[tuple[str, str]]) -> str:
    """Visible breadcrumb. The last item is the current page. Names match JSON-LD."""
    e = html.escape
    last = len(items) - 1
    parts = []
    for index, (name, path) in enumerate(items):
        if index == last:
            parts.append(f'<li><span aria-current="page">{e(name)}</span></li>')
        else:
            parts.append(f'<li><a href="{e(path)}">{e(name)}</a></li>')
    return '<nav aria-label="Breadcrumb"><ol>' + "".join(parts) + "</ol></nav>"


def _capped_city_listings() -> list[tuple[str, str]]:
    """A short, stable set of real listing links.

    The full catalog stays on /inventory. Repeating every home on each town
    page made those pages copies of one another.
    """
    limit = int(_city_copy().get("listing_limit") or 8)
    rows: list[tuple[str, str]] = []
    seen: set[str] = set()
    for home in _registry()["homes"]:
        home_path = listing_path(home)
        if not home_path or home_path in seen:
            continue
        seen.add(home_path)
        rows.append((home_path, home.get("model_name") or "Manufactured home"))
    rows.sort(key=lambda item: item[0])
    return rows[:limit]


def _city_local_section(city: str) -> str:
    e = html.escape
    facts = (_city_copy().get("cities") or {}).get(_city_slug(city)) or {}
    heading = str(facts.get("heading") or "")
    paragraphs = facts.get("paragraphs") or []
    if not heading or not paragraphs:
        return ""
    body = "".join(_paragraph_with_links(str(paragraph)) for paragraph in paragraphs)
    return f'<section aria-label="{e(heading)}"><h2>{e(heading)}</h2>{body}</section>'


def _crawlable_locations_block() -> str:
    e = html.escape
    copy = _city_copy()
    index = copy.get("index") or {}
    facts = copy.get("cities") or {}
    items = []
    for path, city in _city_pages().items():
        blurb = str((facts.get(_city_slug(city)) or {}).get("index_blurb") or "")
        blurb_html = f" {e(blurb)}" if blurb else ""
        items.append(f'<li><a href="{e(path)}">Homes in {e(city)}, TX</a>.{blurb_html}</li>')
    inventory_href = str(index.get("inventory_href") or "/inventory")
    inventory_label = str(index.get("inventory_label") or "Home inventory")
    contact_href = str(index.get("contact_href") or "/contact")
    contact_label = str(index.get("contact_label") or "Showroom contact page")
    return (
        f"{_breadcrumb_nav([('Home', '/'), ('Locations', '/locations')])}"
        f"<h1>{e(str(index.get('heading') or 'Locations'))}</h1>"
        f"<p>{e(str(index.get('intro') or ''))}</p>"
        f"<ul>{''.join(items)}</ul>"
        f'<p><a href="{e(inventory_href)}">{e(inventory_label)}</a>. '
        f'<a href="{e(contact_href)}">{e(contact_label)}</a>.</p>'
        f"{_storefront_links('/locations')}"
    )


def _locations_itemlist() -> dict:
    return {
        "@context": "https://schema.org",
        "@type": "ItemList",
        "name": "Town pages",
        "itemListElement": [
            {
                "@type": "ListItem",
                "position": index,
                "name": f"Homes in {city}, TX",
                "url": _base() + path,
            }
            for index, (path, city) in enumerate(_city_pages().items(), start=1)
        ],
    }


def _city_shopper_sentence(city: str) -> str:
    """Town-page intro. Same words as the React cityShopperSentence."""
    return (
        f"Homes for shoppers in {city}, TX at {business_name()}, {business_address()}. "
        f"{_DELIVERY_LINE} Call {business_phone()}."
    )


def _crawlable_city_block(city: str) -> str:
    e = html.escape
    path = next((item for item, name in _city_pages().items() if name == city), "")
    # Listing links point at real homes. The homes are at the Huffman showroom,
    # not parked in this city. The full catalog is /inventory.
    items = [
        f'<li><a href="{e(href)}">{e(label)}</a></li>' for href, label in _capped_city_listings()
    ]
    return (
        f"{_breadcrumb_nav([('Home', '/'), ('Locations', '/locations'), (f'Homes in {city}, TX', path)])}"
        f"<h1>Manufactured &amp; Mobile Homes in {e(city)}, TX</h1>"
        f"<p>{e(_city_shopper_sentence(city))} Homes and floorplans offered by our "
        f"{e(business_city())} showroom:</p>"
        f"{_city_local_section(city)}"
        f"{_storefront_links(path)}"
        f"<ul>{''.join(items)}</ul>"
        f'<p><a href="/appointments">Book a showroom visit</a></p>'
        f'<p>Call <a href="{_tel_href()}">{e(business_phone())}</a>. '
        f"{e(business_address())}. {e(business_hours())}.</p>"
    )


def render_spa_response(full_path: str) -> Response | None:
    """SEO-aware response for an SPA path; None means caller falls through
    to its default file handling. Never raises."""
    try:
        return _render_spa_response(full_path)
    except Exception as e:
        logger.warning(
            f"SEO render_spa_response: rendering failed for {full_path!r}, falling through: {e}"
        )
        return None


def _render_spa_response(full_path: str) -> Response | None:
    raw_path = "/" + full_path if full_path else "/"
    path = "/" + full_path.strip("/") if full_path else "/"
    base = _base()

    # 1. Legacy quote URLs -> matching detail page. Canonical quote routes are
    # permanent; de-duplication aliases are temporary because their survivor
    # can disappear and let the original plan become canonical again.
    if _QUOTE_RE.match(path):
        reg = _registry()
        quote_key = path.rstrip("/")
        target = reg["quote_redirects"].get(quote_key)
        if target:
            return RedirectResponse(target, status_code=301)
        alias_target = reg["quote_alias_redirects"].get(quote_key)
        if alias_target:
            return RedirectResponse(
                alias_target,
                status_code=302,
                headers={"Cache-Control": "no-store"},
            )
        return RedirectResponse("/inventory", status_code=301)

    # 2. Legacy aliases for the listing hub -> new /inventory.
    if path.lower() in ("/home", "/index.html"):
        return RedirectResponse("/inventory", status_code=301)

    # 2b. Legacy vendor marketing/brand/city pages -> closest relevant page (301).
    #     Preserves the old site's search equity instead of hard-404ing on cutover.
    vendor_target = _LEGACY_VENDOR_REDIRECTS.get(path.lower()) or _LEGAL_REDIRECTS.get(path.lower())
    if vendor_target:
        return RedirectResponse(vendor_target, status_code=301)
    thank_you_target = _THANK_YOU_ALIASES.get(path.lower())
    if thank_you_target:
        return RedirectResponse(thank_you_target, status_code=301)

    # 3. One URL per page: trailing-slash (or doubled-slash) and case variants of
    #    public routes 301 to the canonical no-slash, lowercase form.
    if path.lower() in PUBLIC_ROUTES and path != path.lower():
        return RedirectResponse(path.lower(), status_code=301)
    if path in PUBLIC_ROUTES and raw_path != path:
        return RedirectResponse(path, status_code=301)

    no_cache = {
        "Cache-Control": "no-cache, no-store, must-revalidate",
        "Pragma": "no-cache",
        "Expires": "0",
    }

    # 3b. City landing pages: 200 + city-targeted head/body. A local-SEO page per
    #     served city — recovers the legacy vendor city pages (which used to 301
    #     to /inventory and bleed their backlink equity) and targets high-intent
    #     "manufactured homes in {city}" queries.
    city = _city_pages().get(path.lower())
    if city:
        if raw_path != path:
            return RedirectResponse(path, status_code=301)
        title = f"Manufactured Homes in {city}, TX | {business_name()}"
        desc = _city_shopper_sentence(city)
        jsonld = [
            _local_business_jsonld(),
            _webpage_jsonld(title, desc, path),
            _service_area_jsonld(city, path),
            _breadcrumb_trail(
                [
                    ("Home", base + "/"),
                    ("Locations", base + "/locations"),
                    (f"Homes in {city}, TX", base + path),
                ]
            ),
        ]
        itemlist = _inventory_itemlist_jsonld()
        if itemlist:
            jsonld.append(itemlist)
        head = _head_block(title, desc, base + path, jsonld=jsonld)
        return HTMLResponse(_inject(_shell(), head, _crawlable_city_block(city)), headers=no_cache)

    # 3c. High-intent home-type pages: preserve the legacy category URLs while
    #     serving a truthful, filtered link graph instead of generic inventory.
    category_path = path.lower()
    category = HOME_CATEGORY_PAGES.get(category_path)
    if category:
        if raw_path != category_path:
            return RedirectResponse(category_path, status_code=301)
        reg = _registry()
        inventory_ok = reg["inventory_ok"]
        category_homes = _category_homes(category, reg)
        if not inventory_ok or not category_homes:
            outage = not inventory_ok
            title = (
                "Inventory temporarily unavailable"
                if outage
                else f"No {category['classification']} homes listed"
            )
            head = _head_block(
                f"{title} | {business_name()}",
                "Browse all manufactured homes or contact our team for current options.",
                base + "/inventory",
                noindex=True,
            )
            return HTMLResponse(
                _inject(
                    _shell(),
                    head,
                    _crawlable_category_recovery_block(category, outage=outage),
                ),
                status_code=503 if outage else 404,
                headers=no_cache,
            )
        itemlist = _inventory_itemlist_jsonld(classification=category["classification"])
        jsonld = [
            _local_business_jsonld(),
            _webpage_jsonld(category["title"], category["description"], category_path),
            _breadcrumb_trail(
                [
                    ("Home", base + "/"),
                    ("Inventory", base + "/inventory"),
                    (category["heading"], base + category_path),
                ]
            ),
        ]
        if itemlist:
            jsonld.append(itemlist)
        head = _head_block(
            category["title"],
            category["description"],
            base + category_path,
            jsonld=jsonld,
        )
        return HTMLResponse(
            _inject(_shell(), head, _crawlable_category_block(category)), headers=no_cache
        )

    # 3d. In-stock listing pages: /homes/<stock-id>-<slug> for special deals
    #     and pre-owned units. Sold or removed stock ids return 410.
    if parse_home_path(path):
        if raw_path != path:
            return RedirectResponse(path, status_code=301)
        reg = _registry()
        if not reg["inventory_ok"]:
            head = _head_block(
                f"Inventory temporarily unavailable | {business_name()}",
                "Browse all manufactured homes or contact our team for current options.",
                base + "/inventory",
                noindex=True,
            )
            return HTMLResponse(
                _inject(_shell(), head, _crawlable_home_gone_block()),
                status_code=503,
                headers=no_cache,
            )
        home = match_instock_home(path, reg["homes"])
        if home is None:
            head = _head_block(
                f"Home no longer listed | {business_name()}",
                "This home is sold or has been removed from inventory.",
                base + "/inventory",
                noindex=True,
            )
            return HTMLResponse(
                _inject(_shell(), head, _crawlable_home_gone_block()),
                status_code=410,
                headers=no_cache,
            )
        canonical_path = listing_path(home)
        if canonical_path and unquote(path) != unquote(canonical_path):
            return RedirectResponse(canonical_path, status_code=301)
        canonical_url = base + (canonical_path or path)
        title = _listing_document_title(home.get("model_name"))
        description = _listing_meta_description(
            home.get("model_name"),
            _listing_spec_bits(home),
        )
        images = listing_page_images(home)
        image_alt = _listing_image_alt(home, images[0], 1, len(images)) if images else None
        lcp_href = _inventory_lcp_href()
        head = _head_block(
            title,
            description,
            canonical_url,
            og_image=images[0] if images else None,
            og_image_alt=image_alt,
            jsonld=[
                x
                for x in (
                    _listing_product_jsonld(home, canonical_url),
                    _unpriced_listing_jsonld(home, canonical_url),
                    _breadcrumb_jsonld(
                        home.get("model_name") or "Manufactured Home", canonical_url
                    ),
                )
                if x
            ],
            preload_image=lcp_href,
        )
        return HTMLResponse(
            _inject(
                _shell(),
                head,
                _crawlable_home_listing_block(home),
                paint_lcp=lcp_href == LCP_IMAGE_PATH,
            ),
            headers=no_cache,
        )

    # 4. Live legacy detail/plan URLs: 200 + per-home head + crawlable body.
    m = _DETAIL_RE.match(path)
    if m:
        reg = _registry()
        route_key = (m.group(1).lower(), m.group(2))
        home = reg["detail_by_route"].get(route_key)
        if home is None:
            alias_target = reg["detail_alias_redirects"].get(route_key)
            if alias_target:
                return RedirectResponse(
                    alias_target,
                    status_code=302,
                    headers={"Cache-Control": "no-store"},
                )
            # Lot homes (special deals / pre-owned) have no legacy detail_url;
            # their canonical page is /homes/<stock>-<slug>. A bare
            # /inventory-detail/<stock id> deep link (old shares, the SPA's
            # legacy-intent route) must reach that page instead of 404ing.
            # Only the inventory-detail family maps to stock ids; /plan/ ids
            # are catalog plan ids and must never resolve to a lot home.
            # Temporary + no-store because lot stock sells and disappears.
            if route_key[0] == "inventory-detail":
                stock_target = reg["instock_path_by_stock"].get(route_key[1])
                if stock_target:
                    return RedirectResponse(
                        stock_target,
                        status_code=302,
                        headers={"Cache-Control": "no-store"},
                    )
            head = _head_block(
                "Home not found | " + business_name(),
                "This home is no longer listed.",
                base + "/inventory",
                noindex=True,
            )
            return HTMLResponse(_inject(_shell(), head, None), status_code=404, headers=no_cache)
        canonical_path = reg["detail_path_by_route"][route_key]
        # One URL per home: slash/no-slash and slug variants 301 to the
        # exact legacy path that carries the indexed equity. Compare on the
        # percent-DECODED form: the registry stores the ENCODED legacy path
        # (urlparse does not decode) while Starlette DECODES the request path,
        # so a raw `!=` on a %-encoded slug (e.g. "é" == "%C3%A9") made the
        # canonical 301 to itself forever (ERR_TOO_MANY_REDIRECTS). unquote()
        # on both sides makes the canonical reachable (200) while still 301ing
        # genuinely different slug variants for the same id.
        if unquote(raw_path) != unquote(canonical_path):
            return RedirectResponse(canonical_path, status_code=301)
        canonical_url = base + canonical_path
        title = _listing_document_title(home.get("model_name"))
        description = _listing_meta_description(
            home.get("model_name"),
            _listing_spec_bits(home),
            for_sale=True,
        )
        lcp_href = _inventory_lcp_href()
        head = _head_block(
            title,
            description,
            canonical_url,
            og_image=_first_image(home),
            jsonld=[
                x
                for x in (
                    _product_jsonld(home, canonical_url),
                    _unpriced_listing_jsonld(home, canonical_url),
                )
                if x
            ]
            + [_breadcrumb_jsonld(home.get("model_name") or "Manufactured Home", canonical_url)],
            preload_image=lcp_href,
        )
        return HTMLResponse(
            _inject(
                _shell(),
                head,
                _crawlable_detail_block(home),
                paint_lcp=lcp_href == LCP_IMAGE_PATH,
            ),
            headers=no_cache,
        )

    # 5. Known public static routes: 200 + route meta (+ crawlable body block).
    if path in PUBLIC_ROUTES:
        title, description = PUBLIC_ROUTES[path]
        jsonld = (
            [_local_business_jsonld()]
            if path
            in (
                "/",
                "/inventory",
                "/locations",
                "/contact",
                "/about",
                "/financing",
                "/faq",
                "/warranty",
                "/delivery",
            )
            else []
        )
        if path == "/":
            jsonld.append(_website_jsonld())
            jsonld.append(_webpage_jsonld(title, description, path, page_type="CollectionPage"))
        elif path == "/inventory":
            jsonld.append(_webpage_jsonld(title, description, path, page_type="CollectionPage"))
            jsonld.append(
                _breadcrumb_trail(
                    [
                        ("Home", base + "/"),
                        ("Inventory", base + "/inventory"),
                    ]
                )
            )
        if path in ("/", "/inventory"):
            itemlist = _inventory_itemlist_jsonld()
            if itemlist:
                jsonld.append(itemlist)
        if path == "/locations":
            jsonld.append(_webpage_jsonld(title, description, path))
            jsonld.append(
                _breadcrumb_trail(
                    [
                        ("Home", base + "/"),
                        ("Locations", base + "/locations"),
                    ]
                )
            )
            jsonld.append(_locations_itemlist())
        if path == "/faq":
            jsonld.append(_faqpage_jsonld())
        lcp_href = _inventory_lcp_href() if path in ("/", "/inventory") else None
        thank_you = path == "/thank-you"
        head = _head_block(
            title,
            description,
            base + (path if path != "/" else "/"),
            jsonld=jsonld,
            preload_image=lcp_href,
            noindex=thank_you,
            include_analytics=True if thank_you else None,
        )
        if path in ("/", "/inventory"):
            body = _crawlable_inventory_block(hub=path == "/inventory")
        elif path == "/locations":
            body = _crawlable_locations_block()
        elif path == "/contact":
            body = _crawlable_contact_block()
        elif path == "/appointments":
            body = _crawlable_appointments_block()
        elif path == "/about":
            body = _crawlable_about_block()
        elif path == "/financing":
            body = _crawlable_financing_block()
        elif path == "/faq":
            body = _crawlable_faq_block()
        elif path == "/warranty":
            body = _crawlable_warranty_block()
        elif path == "/delivery":
            body = _crawlable_delivery_block()
        elif path == "/chat":
            body = _crawlable_chat_block()
        elif path == "/thank-you":
            body = _crawlable_thank_you_block()
        elif path in ("/privacy", "/terms"):
            body = _crawlable_legal_block(path.lstrip("/"))
        else:
            body = None
        return HTMLResponse(
            _inject(
                _shell(),
                head,
                body,
                paint_lcp=path in ("/", "/inventory") and lcp_href == LCP_IMAGE_PATH,
            ),
            headers=no_cache,
        )

    # 6. Operator/admin routes: 200, noindex.
    if any(path.startswith(p) or path == p.rstrip("/") for p in NOINDEX_PREFIXES):
        head = _head_block(business_name(), "Operator tools.", base + path, noindex=True)
        return HTMLResponse(_inject(_shell(), head, None), headers=no_cache)

    # 7. Anything else the caller can't match to a real file: defer to
    #    caller for file checks; caller asks us again via render_not_found.
    return None


def render_not_found() -> Response:
    """404 (real status) with the SPA shell — kills the soft-404 pattern."""
    head = _head_block(
        f"Page not found | {business_name()}",
        f"The page you requested does not exist. Browse homes for sale at {business_name()}.",
        _base() + "/inventory",
        noindex=True,
    )
    return HTMLResponse(
        _inject(_shell(), head, None),
        status_code=404,
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


# Date the public home, inventory, and listing templates last changed.
# Listing records keep a later timestamp when the home itself was updated after this.
# Town pages and /locations use content_lastmod from cityLocalFacts.json.
_SEO_TEMPLATE_LASTMOD = "2026-10-18"


def _template_lastmod_paths() -> set[str]:
    return {"/", "/inventory", "/contact", "/about", *HOME_CATEGORY_PAGES, *_city_pages()}


def _url_entry(loc: str, lastmod: str | None = None) -> str:
    loc_xml = f"  <url><loc>{html.escape(loc)}</loc>"
    if lastmod:
        return loc_xml + f"<lastmod>{html.escape(lastmod)}</lastmod></url>"
    return loc_xml + "</url>"


def _listing_sitemap_lastmod(home: dict) -> str:
    recorded = listing_lastmod(home)
    if recorded >= _SEO_TEMPLATE_LASTMOD:
        return recorded
    return _SEO_TEMPLATE_LASTMOD


# ── robots.txt and sitemap.xml ──────────────────────────────────────────────


@router.get(ANALYTICS_BOOTSTRAP_PATH)
def analytics_bootstrap_js() -> Response:
    """Static first-party analytics bootstrap (no secrets, no IDs inside; it
    reads the inert JSON config block and no-ops when that block is absent)."""
    return Response(
        content=_ANALYTICS_BOOTSTRAP_JS,
        media_type="application/javascript; charset=utf-8",
        headers={"Cache-Control": "public, max-age=300"},
    )


@router.get("/robots.txt", response_class=PlainTextResponse)
def robots_txt() -> PlainTextResponse:
    # Crawling policy, not access control (auth covers that). Assets and the
    # public GET APIs the SPA renders from stay crawlable on purpose — and we
    # deliberately do NOT block AI crawlers: the business wants AI visibility.
    disallows = "\n".join(
        f"Disallow: {p}"
        for p in (
            "/crm",
            "/documents",
            "/document-center",
            "/analytics",
            "/studio",
            "/ad-studio",
            "/system",
            "/staff",
            "/team",
            "/chat-history",
            "/manage-inventory",
            "/photos",
            "/copilot",
            "/ops-copilot",
            "/hub/",
            "/app/",
            "/api/admin/",
            "/api/deals",
            "/api/leads",
            "/api/email/",
            "/api/documents/",
        )
    )
    body = f"User-agent: *\n{disallows}\n\nSitemap: {_base()}/sitemap.xml\n"
    return PlainTextResponse(body)


@router.get("/sitemap.xml")
def sitemap_xml() -> Response:
    base = _base()
    static_paths = [
        "/",
        "/inventory",
        "/contact",
        "/appointments",
        "/chat",
        "/about",
        "/financing",
        "/faq",
        "/warranty",
        "/delivery",
        "/privacy",
        "/terms",
        "/locations",
    ]
    dated = _template_lastmod_paths()
    city_lastmod = _city_content_lastmod()

    def _static_lastmod(static_path: str) -> str | None:
        if static_path == "/locations":
            return city_lastmod
        if static_path in dated:
            return _SEO_TEMPLATE_LASTMOD
        return None

    entries_xml = [_url_entry(base + path, _static_lastmod(path)) for path in static_paths]
    entries_xml += [_url_entry(base + path, city_lastmod) for path in sorted(_city_pages())]
    reg = _registry()
    if reg["inventory_ok"]:
        entries_xml += [
            _url_entry(base + path, _SEO_TEMPLATE_LASTMOD)
            for path, category in sorted(HOME_CATEGORY_PAGES.items())
            if _category_homes(category, reg)
        ]
    # Legacy detail and plan pages changed with this template (links and price line).
    entries_xml += [
        _url_entry(base + path, _SEO_TEMPLATE_LASTMOD)
        for path in sorted(reg["detail_path_by_route"].values())
    ]
    home_entries: list[tuple[str, str]] = []
    if reg["inventory_ok"]:
        seen_home_paths: set[str] = set()
        for home in reg["homes"]:
            path_value = listing_path(home)
            if not path_value or path_value in seen_home_paths:
                continue
            seen_home_paths.add(path_value)
            home_entries.append((base + path_value, _listing_sitemap_lastmod(home)))
        home_entries.sort(key=lambda item: item[0])
    entries_xml += [_url_entry(loc, lastmod) for loc, lastmod in home_entries]
    entries = "\n".join(entries_xml)
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"{entries}\n</urlset>\n"
    )
    return Response(content=xml, media_type="application/xml")
