"""
@file sites.py
@brief Picks the site reader for a link: Suikora, DramaFren v2, or Narto Drama (also reached through
       the older DramaFren links).

Standalone use (see --help):
    python -m src.sites <URL>      which site reads this link
"""

import argparse
import sys

from .providers.dramafren import series as dramafren
from .providers.narto import series as narto
from .providers.suikora import series as suikora


def _reader(text: str):
    """@brief Module that reads a link, told by its host (and msdb_book for DramaFren v2)."""
    if suikora.is_suikora(text):
        return suikora
    return dramafren if dramafren.is_dramafren_v2(text) else narto


def resolve(text: str) -> tuple[str, str | None]:
    """
    @brief Turns what the user typed into a series page URL.
    @param text A DramaFren, Narto Drama or Suikora URL.
    @return (page URL, expected series ID or None).
    """
    return _reader(text).resolve(text)


def load_series(page_url: str, expected_id: str | None = None) -> narto.Series:
    """@brief Reads a series from a page URL given by resolve (the host tells the site)."""
    return _reader(page_url).load_series(page_url, expected_id)


def main(argv=None) -> int:
    """@brief Command-line entry point: prints the page URL a link resolves to."""
    parser = argparse.ArgumentParser(description="Show the series page a link resolves to.")
    parser.add_argument("target", help="DramaFren, Narto Drama or Suikora URL")
    args = parser.parse_args(argv)
    try:
        print(resolve(args.target)[0])
    except (narto.SeriesError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
