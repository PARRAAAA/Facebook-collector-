#!/usr/bin/env bash
# Run from the project root: bash inputs/collectors/fb_commands.sh
set -euo pipefail

uv run python -m inputs.search "iphone 13" vancouver CA
uv run python -m inputs.search "samsung galaxy s24" vancouver CA
uv run python -m inputs.search "google pixel 8" vancouver CA

# Custom searches and JSON export:
# uv run python -m inputs.search "iphone 15 pro" montreal CA --min-price 100 --max-price 900
# uv run python -m inputs.search "iphone 14" miami US --output data/results/iphone-14-miami.json
