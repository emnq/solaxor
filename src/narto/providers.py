"""
@file providers.py
@brief Provider list (providers.json): sites, their providers, status and last test date.

providers.json lists the sites the tool reads ("narto", "dramafren", "suikora").
Each site names its own providers (the apps behind its series), so a provider
of the same name on two sites is two entries: "storyreel" of Narto Drama is not
necessarily "storyreel" of Suikora. A site entry holds:
- name: display name;
- providers: provider key (lower case name given by the site) -> entry;
- via: for a site that is only an entry point (DramaFren), the site that serves
  its series and therefore its providers;
- note: optional.
A provider entry holds:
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
    python -m src.narto.providers [SITE] [PROVIDER]
"""

import argparse
import json
import sys
from pathlib import Path

PROVIDERS_FILE = Path(__file__).with_name("providers.json")
STATUSES = ("supported", "limited", "failing", "drm", "untested")
## Site of the series read from Narto Drama pages (also the default of every function here).
NARTO = "narto"


def load(path: Path = PROVIDERS_FILE) -> dict:
    """
    @brief Reads the site list.
    @return Its content, or an empty dict when the file is missing or invalid.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


SITES = load()


def site_name(site: str) -> str:
    """@brief Display name of a site (the key itself when unknown)."""
    return (SITES.get(site) or {}).get("name") or site.capitalize() or "unknown"


def providers_of(site: str) -> dict:
    """@brief Provider entries of a site, following "via" for an entry-point site such as DramaFren."""
    entry = SITES.get(site) or {}
    if entry.get("via") in SITES:
        entry = SITES[entry["via"]]
    return entry.get("providers") or {}


def info(provider: str, site: str = NARTO) -> dict:
    """
    @brief Everything known about a provider of a site, with defaults for unknown ones.
    @param provider Name given by the site (e.g. "goodshort").
    @param site Site key (e.g. "narto", "suikora").
    @return Dict with name, status, tested ("" if never), note, limit and caution.
    """
    entry = providers_of(site).get(provider) or {}
    status = entry.get("status", "untested")
    return {
        "name": entry.get("name") or provider.capitalize() or "unknown",
        "status": status if status in STATUSES else "untested",
        "tested": entry.get("tested", ""),
        "note": entry.get("note", ""),
        "limit": entry.get("limit", "") or ("partial" if status == "limited" else ""),
        "caution": entry.get("caution", ""),
    }


def name(provider: str, site: str = NARTO) -> str:
    """@brief Display name of a provider, from the name the site gives it."""
    return info(provider, site)["name"]


def label(provider: str, site: str = NARTO) -> str:
    """@brief Short plain-text status, such as "supported 2026-12-06" or "untested"."""
    entry = info(provider, site)
    text = entry["status"] + (f" {entry['tested']}" if entry["tested"] else "")
    return text + (f", {entry['limit']}" if entry["limit"] else "")


def warning(provider: str, site: str = NARTO) -> str:
    """@brief Warning to show before downloading from a provider ("" when it is supported without caution)."""
    entry = info(provider, site)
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
    parser = argparse.ArgumentParser(description="List the sites, their providers and their status.")
    parser.add_argument("site", nargs="?", help="only show this site (narto, dramafren, suikora)")
    parser.add_argument("provider", nargs="?", help="only show this provider (name given by the site, e.g. goodshort)")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    """@brief Command-line entry point: prints the providers of each site."""
    args = parse_args(argv)
    sites = [args.site.lower()] if args.site else sorted(SITES)
    for site in sites:
        entry = SITES.get(site)
        if entry is None:
            print(f"Unknown site: {site}", file=sys.stderr)
            return 1
        via = f" (series read from {site_name(entry['via'])})" if entry.get("via") else ""
        print(f"{site_name(site)}{via}")
        keys = [args.provider.lower()] if args.provider else sorted(providers_of(site))
        for key in keys:
            data = info(key, site)
            print(f"  {data['name']:<12} {label(key, site):<50} {data['note']}".rstrip())
    return 0


if __name__ == "__main__":
    sys.exit(main())
