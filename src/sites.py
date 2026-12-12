"""
@file sites.py
@brief Picks the site reader for a link: Suikora, or Narto Drama (also reached through DramaFren).

Standalone use (see --help):
    python -m src.sites <URL>      which site reads this link
"""

import argparse
import sys

from .narto import series as narto
from .suikora import series as suikora


def resolve(text: str) -> tuple[str, str | None]:
    """
    @brief Turns what the user typed into a series page URL.
    @param text A DramaFren, Narto Drama or Suikora URL.
    @return (page URL, expected series ID or None).
    """
    return suikora.resolve(text) if suikora.is_suikora(text) else narto.resolve(text)


def load_series(page_url: str, expected_id: str | None = None) -> narto.Series:
    """@brief Reads a series from a page URL given by resolve (the host tells the site)."""
    reader = suikora if suikora.is_suikora(page_url) else narto
    return reader.load_series(page_url, expected_id)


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
