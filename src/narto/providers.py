"""
@file providers.py
@brief Provider list (providers.json): display names, status and last test date.

Narto Drama shows series from several apps ("providers"); a watch page names
its provider in movieSourceAppName. providers.json maps that name to:
- name: display name;
- status: "supported" (a full series was downloaded and merged on the "tested"
  date), "limited" (downloads work on that date, but only part of each series
  is available, for example the free episodes), "failing" (tried on that
  date and failed), "drm" (cannot be downloaded) or "untested";
- tested: date of the last try (YYYY-MM-DD);
- note: optional, shown in warnings;
- limit: for "limited", what is available, such as "free episodes only";
- caution: optional, a warning shown even for a supported provider (slow or
  flaky downloads, for example); for "limited", it replaces the default warning.
A provider missing from the file counts as untested.

Standalone use (see --help):
    python -m src.narto.providers
"""

import argparse
import json
import sys
from pathlib import Path

PROVIDERS_FILE = Path(__file__).with_name("providers.json")
STATUSES = ("supported", "limited", "failing", "drm", "untested")


def load(path: Path = PROVIDERS_FILE) -> dict:
    """
    @brief Reads the provider list.
    @return Its content, or an empty dict when the file is missing or invalid.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


PROVIDERS = load()


def info(provider: str) -> dict:
    """
    @brief Everything known about a provider, with defaults for unknown ones.
    @param provider Name given by the site (e.g. "goodshort").
    @return Dict with name, status, tested ("" if never), note, limit and caution.
    """
    entry = PROVIDERS.get(provider) or {}
    status = entry.get("status", "untested")
    return {
        "name": entry.get("name") or provider.capitalize() or "unknown",
        "status": status if status in STATUSES else "untested",
        "tested": entry.get("tested", ""),
        "note": entry.get("note", ""),
        "limit": entry.get("limit", "") or ("partial" if status == "limited" else ""),
        "caution": entry.get("caution", ""),
    }


def name(provider: str) -> str:
    """@brief Display name of a provider, from the name the site gives it."""
    return info(provider)["name"]


def label(provider: str) -> str:
    """@brief Short plain-text status, such as "supported 2026-12-06" or "untested"."""
    entry = info(provider)
    text = entry["status"] + (f" {entry['tested']}" if entry["tested"] else "")
    return text + (f", {entry['limit']}" if entry["limit"] else "")


def warning(provider: str) -> str:
    """@brief Warning to show before downloading from a provider ("" when it is supported without caution)."""
    entry = info(provider)
    note = f" ({entry['note']})" if entry["note"] else ""
    if entry["status"] in ("supported", "limited") and entry["caution"]:
        return f"{entry['name']}: {entry['caution']}"
    if entry["status"] == "supported":
        return ""
    if entry["status"] == "limited":
        return f"{entry['name']}: {entry['limit']}, the later episodes of a series are usually missing."
    if entry["status"] == "failing":
        return f"{entry['name']} failed when last tested on {entry['tested']}{note}: the download will probably fail."
    if entry["status"] == "drm":
        return f"{entry['name']} streams cannot be downloaded{note}."
    return f"{entry['name']} has not been tested yet: the download could fail."


def parse_args(argv=None) -> argparse.Namespace:
    """@brief Command-line options."""
    parser = argparse.ArgumentParser(description="List the providers and their status.")
    parser.add_argument("provider", nargs="?", help="only show this provider (site name, e.g. goodshort)")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    """@brief Command-line entry point: prints the provider list."""
    args = parse_args(argv)
    keys = [args.provider.lower()] if args.provider else sorted(PROVIDERS)
    for key in keys:
        entry = info(key)
        print(f"{entry['name']:<12} {label(key):<50} {entry['note']}".rstrip())
    return 0


if __name__ == "__main__":
    sys.exit(main())
