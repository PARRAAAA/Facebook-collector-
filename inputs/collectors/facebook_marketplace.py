"""QMC's Facebook collector adapted for phone searches.

The sync/async interfaces, Camoufox session, scrolling and HTML cache follow
the original car collector. Prices stay in the listing's original currency.
"""

import asyncio
import hashlib
import logging
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlencode

from camoufox.async_api import AsyncCamoufox
from playwright.async_api import TimeoutError as PlaywrightTimeout
from selectolax.lexbor import LexborHTMLParser as HTMLParser

from app.models import RawObservation

ROOT = Path(__file__).resolve().parent.parent.parent
CACHE_DIR = ROOT / "data" / "raw" / "fb_marketplace"
SESSION_DIR = ROOT / "data" / "fb_session"

MAX_SCROLLS = 60   # upper bound on scroll attempts
STALE_ROUNDS = 5   # stop early if no new IDs after this many scrolls
MIN_PRICE = 0  # Cheap, damaged and parts phones are valid listings.
logger = logging.getLogger(__name__)

# Match accessory/service offers in the primary title. Ignore bundle suffixes
# such as "with case and charger" so actual handsets are kept.
NON_HANDSET_RE = re.compile(
    r"\b(?:cases?|covers?|screen protectors?|tempered glass|chargers?|"
    r"charging cables?|charging stands?|charging docks?|power banks?|"
    r"replacement (?:screens?|batter(?:y|ies)|displays?)|"
    r"(?:screen|battery|display) replacements?|repair(?:s| service)?|"
    r"unlocking service|box only|empty box|wanted|looking for|"
    r"ipad|tablets?|airpods?|earbuds?|headphones?|smartwatch(?:es)?|"
    r"(?:apple|galaxy|pixel) watch)\b",
    re.IGNORECASE,
)

# FB needs a local/non-CN proxy — the Chinese residential proxy gets blocked.
# Use FB_PROXY_URL if set, otherwise no proxy (direct connection).
_FB_PROXY = os.getenv("FB_PROXY_URL")

PROXY_CONFIG: dict | None = {"server": _FB_PROXY} if _FB_PROXY else None


class CollectionError(RuntimeError):
    """Facebook could not be loaded; this is different from zero matches."""


def _cache_path(city: str, query: str) -> Path:
    date = datetime.now(UTC).strftime("%Y-%m-%d")
    d = CACHE_DIR / date
    d.mkdir(parents=True, exist_ok=True)
    safe_query = re.sub(r"[^\w]", "_", query)[:40]
    safe_city = re.sub(r"[^\w-]", "_", city)[:60]
    digest = hashlib.sha256(query.encode()).hexdigest()[:8]
    return d / f"{safe_city}_{safe_query}_{digest}.html"


def parse_price(price_str: str, country: str = "CA") -> tuple[int | None, str | None]:
    """'$45,000' / 'US$11.000' / '$45,000.00' → (amount, currency).

    Handles commas or dots as thousands separators.
    """
    m = re.search(r"(CA\$|US\$|\$)\s*([\d.,]*\d)", price_str)
    if not m:
        return None, None
    prefix, raw_digits = m.group(1), m.group(2)

    # Determine separator: if ends with .XX it's a decimal, otherwise dots are thousands
    if re.search(r"\.\d{2}$", raw_digits):
        clean = raw_digits.rsplit(".", 1)[0].replace(",", "")
    else:
        clean = raw_digits.replace(",", "").replace(".", "")

    price = int(clean) if clean else None
    if price is None:
        return None, None

    if prefix == "CA$":
        currency = "CAD"
    elif prefix == "US$":
        currency = "USD"
    else:
        currency = "USD" if country == "US" else "CAD"
    return price, currency


def _is_accessory_offer(title: str) -> bool:
    primary = re.split(
        r"\b(?:with|comes with|includes?|including)\b|\s\+\s", title,
        maxsplit=1, flags=re.IGNORECASE,
    )[0]
    primary = re.sub(
        r"\b(?:case|charger|box)\s+included\b", "", primary, flags=re.IGNORECASE,
    )
    return bool(NON_HANDSET_RE.search(primary))


def _parse_aria_label(label: str) -> dict | None:
    """Parse aria-label like:
    'iPhone 13 128GB, US$350, Miami, FL, posting 1234'
    'Pixel 8, $350, reduced from $400, Vancouver, BC, posting 1234'

    Returns dict with title, raw_price, location or None if unparseable.
    """
    # Split by comma, but price strings contain commas in numbers
    # Strategy: find the price pattern, then split around it
    price_match = re.search(r"(CA\$|US\$|\$)\s*[\d.,]*\d", label)
    if not price_match:
        return None

    # Everything before the price is the title
    title = label[: price_match.start()].rstrip(", ")

    # Everything after the price — look for location pattern (City, ST)
    after_price = label[price_match.end() :]
    loc_match = re.search(r"([A-Za-z\u00C0-\u024F][\w\u00C0-\u024F .'-]+,\s+[A-Z]{2})", after_price)
    location = loc_match.group(1) if loc_match else None

    return {
        "title": title,
        "raw_price": price_match.group(0),
        "location": location,
    }


def _parse_html(
    html: str, country: str, *, min_price: int = MIN_PRICE,
    max_price: int | None = None, include_accessories: bool = False,
) -> list[RawObservation]:
    """Parse saved HTML using aria-label on item links. Fast, no Playwright calls."""
    tree = HTMLParser(html)
    links = tree.css('a[href*="/marketplace/item/"]')

    seen_ids: set[str] = set()
    results = []

    for link in links:
        href = link.attributes.get("href", "")
        label = link.attributes.get("aria-label", "")

        item_id_match = re.search(r"/item/(\d+)", href)
        if not item_id_match:
            continue
        source_id = item_id_match.group(1)

        if source_id in seen_ids:
            continue

        if not label:
            continue

        parsed = _parse_aria_label(label)
        if not parsed:
            continue

        raw_title = parsed["title"]
        price, currency = parse_price(parsed["raw_price"], country)

        # Filter: price floor
        if price is None or price < min_price:
            continue
        if max_price is not None and price > max_price:
            continue
        if not raw_title or (not include_accessories and _is_accessory_offer(raw_title)):
            continue

        clean_url = f"https://www.facebook.com/marketplace/item/{source_id}/"

        obs = RawObservation(
            source_listing_id=source_id,
            url=clean_url,
            raw_title=raw_title,
            raw_payload={
                "aria_label": label,
                "raw_price_text": parsed["raw_price"],
                "scraped_at": datetime.now(UTC).isoformat(),
            },
            original_price=price,
            original_currency=currency,
            raw_location=parsed["location"],
            country_code=country,
            status="active",
        )
        results.append(obs)
        seen_ids.add(source_id)

    return results


async def collect_listings(
    query: str, city: str = "vancouver", country: str = "CA", *,
    min_price: int = MIN_PRICE, max_price: int | None = None,
    include_accessories: bool = False, session_dir: Path | None = None,
) -> list[RawObservation]:
    country = country.upper()
    if country not in {"CA", "US"}:
        raise ValueError("This collector supports CA and US price formats.")
    if not query.strip() or not re.fullmatch(r"[\w-]+", city):
        raise ValueError("Provide a search query and a Marketplace city slug or numeric ID.")
    if min_price < 0 or (max_price is not None and max_price < min_price):
        raise ValueError("Price bounds must satisfy 0 <= min_price <= max_price.")
    session_dir = Path(session_dir) if session_dir is not None else SESSION_DIR
    # Use saved session if available (run fb_login.py first)
    use_session = session_dir.exists() and any(session_dir.iterdir())
    launch_opts = dict(headless=True, proxy=PROXY_CONFIG, os="windows", i_know_what_im_doing=True)
    if use_session:
        launch_opts["persistent_context"] = True
        launch_opts["user_data_dir"] = str(session_dir)

    async with AsyncCamoufox(**launch_opts) as browser_or_ctx:
        if use_session:
            context = browser_or_ctx
        else:
            context = await browser_or_ctx.new_context(
                viewport={"width": 1920, "height": 1080}, locale="en-US"
            )
        page = await context.new_page()

        url = f"https://www.facebook.com/marketplace/{city}/search/?{urlencode({'query': query})}"
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=45000)

            await page.wait_for_selector(
                'a[href*="/marketplace/item/"]', timeout=10000
            )

            # Accumulate item IDs across scrolls to catch cards the DOM drops
            all_ids: set[str] = set()
            # Save the initial cards before the first scroll can remove them.
            initial_html = await page.content()
            all_ids.update(re.findall(r"/marketplace/item/(\d+)", initial_html))
            all_htmls: list[str] = [initial_html]
            stale = 0

            for i in range(MAX_SCROLLS):
                await page.evaluate(
                    "window.scrollBy(0, Math.floor(Math.random() * 400) + 300);"
                )
                await page.wait_for_timeout(1200)

                # Snapshot current IDs in the DOM
                current_ids = set(await page.evaluate("""
                    () => [...document.querySelectorAll('a[href*="/marketplace/item/"]')]
                        .map(a => { const m = a.href.match(/\\/item\\/(\\d+)/); return m ? m[1] : null; })
                        .filter(Boolean)
                """))
                new_ids = current_ids - all_ids
                if new_ids:
                    stale = 0
                    all_ids.update(new_ids)
                else:
                    stale += 1
                    if stale >= STALE_ROUNDS:
                        logger.info("%s: stopped at scroll %s/%s (no new listings)", city, i + 1, MAX_SCROLLS)
                        break

                # Capture every new batch before virtualized cards disappear.
                if new_ids:
                    all_htmls.append(await page.content())

            # Labels/prices can finish rendering even when no new IDs appear.
            all_htmls.append(await page.content())

            # Merge all snapshots into one cache file — parse deduplicates by ID
            merged = "\n".join(all_htmls)
            _cache_path(city, query).write_text(merged, encoding="utf-8")

        except PlaywrightTimeout as exc:
            raise CollectionError(
                f"Facebook timed out for {city}. Check your login with "
                "'uv run python -m inputs.collectors.fb_login'."
            ) from exc
        except Exception as exc:
            raise CollectionError(f"Facebook collection failed for {city}: {exc}") from exc
        finally:
            if not use_session:
                await context.close()

    # Parse from saved HTML — instant
    observations = _parse_html(
        merged, country, min_price=min_price, max_price=max_price,
        include_accessories=include_accessories,
    )
    logger.info("%s: %s listings", city, len(observations))
    return observations


def collect(
    query: str, city: str = "vancouver", country: str = "CA", *,
    min_price: int = MIN_PRICE, max_price: int | None = None,
    include_accessories: bool = False, session_dir: Path | None = None,
) -> list[RawObservation]:
    """Sync wrapper — matches the interface of other collectors."""
    return asyncio.run(collect_listings(
        query, city, country, min_price=min_price, max_price=max_price,
        include_accessories=include_accessories, session_dir=session_dir,
    ))
