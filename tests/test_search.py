import json
import subprocess
import sys
from html import escape


def run_search(*args):
    return subprocess.run(
        [sys.executable, "-m", "inputs.search", *map(str, args)],
        capture_output=True, text=True,
    )


def test_cached_search_exports_filtered_sorted_json_without_a_browser(tmp_path):
    html_path = tmp_path / "phones.html"
    output_path = tmp_path / "results" / "phones.json"
    cards = []
    for item_id, title, price in [
        ("1", "iPhone 13", 500), ("2", "iPhone 13 256GB", 250),
        ("3", "iPhone 12", 200), ("4", "iPhone 13 case", 30),
    ]:
        label = escape(f"{title}, ${price}, Vancouver, BC", quote=True)
        cards.append(f'<a href="/marketplace/item/{item_id}/" aria-label="{label}"></a>')
    html_path.write_text("\n".join(cards))
    result = run_search("iphone", "vancouver", "CA", "--html", html_path,
                        "--filter", "13", "--output", output_path, "--json")
    assert result.returncode == 0, result.stderr
    rows = json.loads(result.stdout)
    assert [r["source_listing_id"] for r in rows] == ["2", "1"]
    assert json.loads(output_path.read_text()) == rows
    assert rows[0]["original_currency"] == "CAD"


def test_invalid_price_range_is_a_command_error(tmp_path):
    path = tmp_path / "phones.html"
    path.write_text("")
    result = run_search("iphone", "--html", path, "--min-price", "500", "--max-price", "100")
    assert result.returncode != 0
    assert "max-price" in result.stderr


def test_missing_cache_file_returns_actionable_error(tmp_path):
    result = run_search("iphone", "--html", tmp_path / "missing.html")
    assert result.returncode != 0
    assert "missing.html" in result.stderr
    assert "Traceback" not in result.stderr


def test_login_command_has_help_without_opening_browser():
    result = subprocess.run(
        [sys.executable, "-m", "inputs.collectors.fb_login", "--help"],
        capture_output=True, text=True, timeout=15,
    )
    assert result.returncode == 0
    assert "--session-dir" in result.stdout
