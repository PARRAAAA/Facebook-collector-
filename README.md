# Facebook Marketplace phone collector

Adapted from `/home/carlos/code/QMC-EXCHANGE/qmc-listings/inputs/collectors/facebook_marketplace.py`.
Uses the same Camoufox browser, saved Facebook login, city/query search, scrolling,
HTML caching, listing-ID deduplication, and sync/async Python interfaces.
Camoufox is pinned to `0.5.9`, the version installed in the car collector.

## Setup

Requires Python 3.12+ and `uv`. From this directory:

```bash
uv sync
uv run python -m camoufox fetch
uv run python -m inputs.collectors.fb_login
```

The login command opens a browser. Log in manually, then close the browser when
you see your feed. The session is saved to `data/fb_session/` and reused on future
searches. Run login on a desktop with a graphical display.

## Search

```bash
uv run python -m inputs.search "iphone 13" vancouver CA
uv run python -m inputs.search "samsung galaxy s24" montreal CA
uv run python -m inputs.search "google pixel 8" miami US
uv run python -m inputs.search "iphone 15 pro" --min-price 100 --max-price 900 --filter "pro"
uv run python -m inputs.search "iphone 14" --output data/results/iphone-14.json
uv run python -m inputs.search "iphone 14" --json
```

The city defaults to `vancouver` and the country to `CA`. Country controls the
currency for a bare `$`; use the matching city/country. `CA$` and `US$` override
that default. Prices follow the original collector's whole-dollar convention
(cents are discarded). JSON includes listing ID, title, URL, price, currency,
location, country, status, the original card label, and collection timestamp.

To reuse the car collector's existing login, close any browser using that profile,
then pass its session directory. This uses that profile directly:

```bash
uv run python -m inputs.search "iphone 13" --session-dir /home/carlos/code/QMC-EXCHANGE/qmc-listings/data/fb_session
```

Set `FB_PROXY_URL` before running login or collection if you use a proxy, just as
in the original collector. The session, HTML snapshots and results under `data/`
are excluded from Git.

## Phone-specific behavior

- Removed the car collector's $1,000 floor and repeated/sequential digit price
  rejection. Low-priced, damaged and parts phones remain eligible.
- Filters accessory and service titles (cases, chargers, replacement screens,
  repairs), wanted ads, and common tablet/watch/headphone results. Handsets bundled
  with a case or charger remain eligible. This is an English title heuristic;
  `--include-accessories` disables it and `--filter TEXT` narrows titles further.
  The search query selects the phone model; there is no fixed brand allowlist.
- Captures the initial cards and each new batch during scrolling, preserving
  listings that Facebook removes from the DOM. Still stops after five stale
  rounds or 60 scroll attempts, as in the original.
- Reports navigation failures instead of treating them as an empty market.

Like the original, this reads search-card `aria-label` data, without opening each
listing. It does not verify condition, storage, battery health, IMEI or seller
claims. Unpriced/Free cards or cards without a parseable label are skipped.
Facebook login gates and markup changes can prevent collection; a timeout does
not prove that there are no listings.

## Python API and cached HTML

```python
from inputs.collectors.facebook_marketplace import collect, collect_listings

phones = collect("iphone 13", "vancouver", "CA", max_price=600)
# In async code: phones = await collect_listings("iphone 13", "vancouver", "CA")
for phone in phones:
    print(phone.raw_title, phone.original_price, phone.original_currency, phone.url)
```

Snapshots are saved in `data/raw/fb_marketplace/YYYY-MM-DD/`. Reparse a specific
snapshot without opening a browser (the query is a label here, not a new search):

```bash
uv run python -m inputs.search "iphone 13" --html path/to/snapshot.html --filter "iphone" --json
uv run pytest
```

Tests use local HTML and mocked browser I/O; they do not contact Facebook.
