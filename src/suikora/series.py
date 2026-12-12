"""
@file series.py
@brief Finds a series on Suikora and reads its episode list.

The page of an episode (https://suikora.com/<lang>/drama/<slug>/<n>) embeds the
episode list of the series (episodesWithServers): one server per episode, with
a `hash` and, for the servers the site resolves later, an empty `url`. The
site's player plays an episode through its own proxy, /s/<hash>/index.m3u8,
which serves the playlist and its segments; that proxy is used here too. The
stream hosts behind it refuse requests that do not come through it.

Standalone use (see --help):
    python -m src.suikora.series <Suikora URL>
"""

import argparse
import html
import json
import re
import sys
import urllib.parse

from .. import narto
from ..narto import providers
from ..narto.series import Episode, Series, SeriesError, check_access, http_get, summary

SITE = "https://suikora.com"
SITE_KEY = "suikora"


def is_suikora(text: str) -> bool:
    """@brief True when the text is a link to suikora.com."""
    host = urllib.parse.urlparse(text.strip().strip("\"'")).netloc.lower()
    return host == "suikora.com" or host.endswith(".suikora.com")


def resolve(text: str) -> tuple[str, str | None]:
    """
    @brief Turns a Suikora link into the page of episode 1 of its series.
    @param text https://suikora.com/<lang>/drama/<slug>[/<episode>]
    @return (page URL, None): Suikora links carry no series ID to check.
    @exception SeriesError When the link does not name a series.
    """
    parsed = urllib.parse.urlparse(text.strip().strip("\"'"))
    match = re.match(r"/(?:([a-z]{2}(?:-[A-Za-z]{2})?)/)?drama/([^/?#]+)", parsed.path)
    if not match:
        raise SeriesError("This Suikora link has no series in it. Use https://suikora.com/<lang>/drama/<series>.")
    lang = match.group(1) or "en"
    return f"{SITE}/{lang}/drama/{match.group(2)}/1", None


def stream_url(server_hash: str) -> str:
    """@brief Playlist URL of an episode, through the site's own proxy (what its player loads)."""
    return f"{SITE}/s/{urllib.parse.quote(server_hash, safe='-_')}/index.m3u8?full=1"


def _episode_list(page: str) -> list:
    """@brief Reads episodesWithServers from the page's flight data (JSON inside a JS string)."""
    marker = 'episodesWithServers\\":'
    start = page.find(marker)
    if start < 0:
        raise SeriesError("Episode list not found on the page. The site may have changed.")
    text = page[start + len(marker):].replace('\\"', '"').replace("\\\\", "\\")
    try:
        items, _ = json.JSONDecoder().raw_decode(text)
    except ValueError as exc:
        raise SeriesError("Episode list unreadable on the page. The site may have changed.") from exc
    return items


def load_series(page_url: str, expected_id: str | None = None) -> Series:
    """
    @brief Reads the title and episode list of a Suikora series from the page of one of its episodes.
    @param page_url Episode page URL (see resolve).
    @param expected_id Unused: Suikora links carry no series ID.
    @return The series; its provider is the name of the first episode's server (e.g. "suikora s2").
    """
    page = http_get(page_url).decode("utf-8", "replace")
    items = _episode_list(page)
    episodes, missing, provider = [], [], ""
    for item in sorted(items, key=lambda i: int(i["number"])):
        servers = [s for s in item.get("servers") or [] if s.get("hash") or s.get("url")]
        if not servers:
            missing.append(int(item["number"]))
            continue
        server = servers[0]
        provider = provider or (server.get("name") or "").strip().lower()
        url = server["url"] if server.get("url") else stream_url(server["hash"])
        episodes.append(Episode(int(item["number"]), url))
    if not episodes:
        raise SeriesError("This series has no playable episode.")

    title = "Series"
    title_match = re.search(r"<title>(.*?)</title>", page, re.S)
    if title_match:
        title = html.unescape(title_match.group(1))
        title = re.sub(r"\s*\|\s*Suikora\s*$", "", title)
        title = re.sub(r"\s+-\s+(?:full episodes free|free drama ready to watch)$", "", title)
        title = re.sub(r"\s+ep\s+\d+$", "", title).strip() or "Series"
    drama_id = re.search(r'dramaId\\":(\d+)', page)
    return Series(title, page_url, drama_id.group(1) if drama_id else "", episodes, provider or "suikora",
                  missing, {}, SITE_KEY)


def parse_args(argv=None) -> argparse.Namespace:
    """@brief Command-line options."""
    parser = argparse.ArgumentParser(description="Show a Suikora series: title, episodes, provider.")
    parser.add_argument("target", help="Suikora URL (https://suikora.com/<lang>/drama/<series>[/<episode>])")
    parser.add_argument("--check", action="store_true", help="also check that the first episode link is readable")
    parser.add_argument("--episodes", action="store_true", help="list the episode stream links")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    """@brief Command-line entry point with plain text output."""
    args = parse_args(argv)
    try:
        series = load_series(*resolve(args.target))
    except (SeriesError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    print(summary(series))
    for warning in (providers.warning(series.provider, series.site), narto.series.missing_warning(series)):
        if warning:
            print(f"Warning: {warning}")
    if args.episodes:
        for episode in series.episodes:
            print(f"{episode.number:4d}  {episode.url}")
    if args.check:
        try:
            check_access(series)
        except (SeriesError, OSError) as exc:
            print(exc, file=sys.stderr)
            return 1
        print("First episode link: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
