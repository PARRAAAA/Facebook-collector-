"""Regression coverage for adapting car collection to phone listings."""

from html import escape
from unittest.mock import AsyncMock, patch

import pytest

from inputs.collectors import facebook_marketplace as fb


def card(item_id, title="iPhone 13 128GB", price="$350", location="Vancouver, BC"):
    label = escape(f"{title}, {price}, {location}, posting {item_id}", quote=True)
    return f'<a href="/marketplace/item/{item_id}/?ref=search" aria-label="{label}"></a>'


@pytest.mark.parametrize("price", ["$35", "$350", "$999", "$1,111", "$1,234"])
def test_keeps_phone_prices_that_car_rules_would_reject(price):
    results = fb._parse_html(card("1", price=price), "CA")
    assert len(results) == 1
    assert results[0].original_price == int(price.replace("$", "").replace(",", ""))


def test_price_and_location_with_reduction_and_explicit_currency():
    html = card("1", price="US$1,100, reduced from US$1,300", location="Montréal, QC")
    result = fb._parse_html(html, "CA")[0]
    assert (result.original_price, result.original_currency) == (1100, "USD")
    assert result.raw_location == "Montréal, QC"
    assert result.raw_title == "iPhone 13 128GB"
    assert result.source_listing_id == "1"
    assert result.url == "https://www.facebook.com/marketplace/item/1/"


@pytest.mark.parametrize("title", [
    "iPhone 16 Pro Max case", "Case for Samsung Galaxy S24", "iPhone 13 screen protector",
    "Samsung Galaxy S23 replacement screen", "iPhone repair service", "Charger for Pixel 9",
    "iPhone 15 box only", "iPhone 14 wanted", "Apple Watch Series 9", "iPad Pro",
])
def test_excludes_accessories_services_and_other_devices(title):
    assert fb._parse_html(card("1", title=title), "CA") == []


@pytest.mark.parametrize("title", [
    "iPhone 13 with case and charger", "Samsung S24 Ultra 256GB unlocked",
    "Google Pixel 8 cracked screen", "iPhone 12 for parts", "OnePlus 12",
    "iPhone 14 screen replaced", "iPhone 15 no box", "Nokia 3310",
])
def test_keeps_handsets_including_bundles_and_damaged_phones(title):
    assert len(fb._parse_html(card("1", title=title), "CA")) == 1


def test_deduplicates_snapshots_without_discarding_later_parseable_card():
    html = '<a href="/marketplace/item/1/"></a>' + card("1") + card("1") + card("2")
    assert [r.source_listing_id for r in fb._parse_html(html, "CA")] == ["1", "2"]


def test_optional_price_range_and_accessories_override():
    html = card("1", price="$25") + card("2", price="$500") + card("3", price="$1500")
    assert [r.source_listing_id for r in fb._parse_html(html, "CA", min_price=100, max_price=1000)] == ["2"]
    assert len(fb._parse_html(card("4", title="iPhone 13 case"), "CA", include_accessories=True)) == 1


def test_cache_names_cannot_escape_data_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(fb, "CACHE_DIR", tmp_path)
    result = fb._cache_path("../../../outside", "iphone / ../ 13")
    assert result.resolve().is_relative_to(tmp_path.resolve())


@pytest.mark.parametrize("country,currency", [("CA", "CAD"), ("US", "USD")])
def test_prices_keep_original_currency(country, currency):
    assert fb.parse_price("$799.99", country) == (799, currency)
    assert fb.parse_price("CA$1.100", country) == (1100, "CAD")


@pytest.mark.asyncio
async def test_collect_preserves_cards_removed_between_scrolls(tmp_path, monkeypatch):
    monkeypatch.setattr(fb, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(fb, "SESSION_DIR", tmp_path / "session")
    monkeypatch.setattr(fb, "MAX_SCROLLS", 2)
    page = AsyncMock()
    page.evaluate.side_effect = [None, ["2"], None, ["3"]]
    page.content.side_effect = [card("1"), card("2"), card("3"), card("3")]
    context = AsyncMock()
    context.new_page.return_value = page
    browser = AsyncMock()
    browser.new_context.return_value = context
    manager = AsyncMock()
    manager.__aenter__.return_value = browser
    with patch.object(fb, "AsyncCamoufox", return_value=manager):
        results = await fb.collect_listings("iphone 13", "vancouver", "CA")
    assert {r.source_listing_id for r in results} == {"1", "2", "3"}
    cached = next((tmp_path / "cache").rglob("*.html")).read_text()
    assert {r.source_listing_id for r in fb._parse_html(cached, "CA")} == {"1", "2", "3"}


@pytest.mark.asyncio
async def test_timeout_is_reported_as_failure_instead_of_empty_market(tmp_path, monkeypatch):
    monkeypatch.setattr(fb, "CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(fb, "SESSION_DIR", tmp_path / "session")
    page = AsyncMock()
    page.goto.side_effect = fb.PlaywrightTimeout("login required or timed out")
    context = AsyncMock()
    context.new_page.return_value = page
    browser = AsyncMock()
    browser.new_context.return_value = context
    manager = AsyncMock()
    manager.__aenter__.return_value = browser
    with patch.object(fb, "AsyncCamoufox", return_value=manager):
        with pytest.raises(fb.CollectionError):
            await fb.collect_listings("iphone")


@pytest.mark.asyncio
async def test_saved_session_stops_on_stale_cards_and_captures_final_labels(tmp_path, monkeypatch):
    monkeypatch.setattr(fb, "CACHE_DIR", tmp_path / "cache")
    profile = tmp_path / "profile"
    profile.mkdir()
    (profile / "prefs.js").write_text("")
    page = AsyncMock()
    page.content.side_effect = ['<a href="/marketplace/item/1/"></a>', card("1")]
    # A sixth scroll would exhaust the side effects and fail the collection.
    page.evaluate.side_effect = [None, ["1"]] * 5
    context = AsyncMock()
    context.new_page.return_value = page
    manager = AsyncMock()
    manager.__aenter__.return_value = context
    with patch.object(fb, "AsyncCamoufox", return_value=manager) as launch:
        results = await fb.collect_listings("iphone", session_dir=profile)
    assert [r.source_listing_id for r in results] == ["1"]
    assert launch.call_args.kwargs["persistent_context"] is True
    assert launch.call_args.kwargs["user_data_dir"] == str(profile)
