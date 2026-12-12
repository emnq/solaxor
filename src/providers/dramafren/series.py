"""
@file series.py
@brief Finds a series on DramaFren v2 (v2.dramafren.org) and reads its episode list.

v2.dramafren.org is not behind the Cloudflare check of the older DramaFren
subdomains, and its series are DramaBox series. A link names the series with
msdb_book (and possibly one episode with msdb_episode). The player gets the
whole episode list from one POST to /wp-admin/admin-ajax.php
(action=msdb_playlist): per episode, plain MP4 links in 1080p, 720p and 540p.
The links expire after about a day; they are read again on every run.

The older links (<provider>.dramafren.org/...?id=<ID>) are not read here: see
narto.series.resolve.

Standalone use (see --help):
    python -m src.providers.dramafren.series <v2.dramafren.org URL>
"""

import argparse
import html
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

from .. import providers
from ..narto.series import USER_AGENT, Episode, Series, SeriesError, check_access, http_get, missing_warning, summary

SITE = "https://v2.dramafren.org"
SITE_KEY = "dramafren"
PROVIDER = "dramabox"
## Video qualities offered by the site, best first (its player starts on 720p).
QUALITIES = ("1080", "720", "540", "auto")


def _query(text: str) -> dict:
    """@brief Query parameters of a typed link."""
    return dict(urllib.parse.parse_qsl(urllib.parse.urlparse(text.strip().strip("\"'")).query))


def is_dramafren_v2(text: str) -> bool:
    """@brief True when the text is a DramaFren link with msdb_book (the v2 site)."""
    host = urllib.parse.urlparse(text.strip().strip("\"'")).netloc.lower()
    return (host == "dramafren.org" or host.endswith(".dramafren.org")) and "msdb_book" in _query(text)


def resolve(text: str) -> tuple[str, str | None]:
    """
    @brief Turns a DramaFren v2 link into the page of its series.
    @param text https://v2.dramafren.org/?msdb_book=<ID>&msdb_lang=<lang>[&msdb_episode=<id>]
    @return (page URL, series ID).
    @exception SeriesError When the link does not name a series.
    """
    query = _query(text)
    book_id, lang = query.get("msdb_book", ""), query.get("msdb_lang", "en")
    if not re.fullmatch(r"\d{5,24}", book_id):
        raise SeriesError("This DramaFren link has no series in it. Copy the link of a series or episode page.")
    if not re.fullmatch(r"[A-Za-z]{2}(?:[-_][A-Za-z]{2})?", lang):
        lang = "en"
    return f"{SITE}/?msdb_book={book_id}&msdb_lang={lang}", book_id


def _playlist(book_id: str, lang: str) -> list:
    """@brief Episode list of a series, as the site's player asks for it."""
    body = urllib.parse.urlencode({"action": "msdb_playlist", "book": book_id, "chapter": "", "lang": lang})
    request = urllib.request.Request(f"{SITE}/wp-admin/admin-ajax.php", data=body.encode("ascii"),
                                     headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            payload = response.read()
    except urllib.error.HTTPError as exc:
        payload = exc.read()  # Errors also come as JSON, with a message.
    try:
        data = json.loads(payload)
        if data["success"]:
            return data["data"]["episodes"]
        reason = data["data"]["message"]
    except (ValueError, KeyError, TypeError):
        reason = "unreadable answer. The site may have changed."
    raise SeriesError(f"DramaFren gave no episode list for ID {book_id}: {reason}")


def _best_source(sources) -> str:
    """@brief Link of the best quality of an episode, "" when it has none."""
    if not isinstance(sources, dict):
        return ""
    links = (sources.get(quality) for quality in QUALITIES)
    return next((link for link in links if isinstance(link, str) and link.startswith("https://")), "")


def load_series(page_url: str, expected_id: str | None = None) -> Series:
    """
    @brief Reads the title and episode list of a DramaFren v2 series.
    @param page_url Series page URL (see resolve).
    @param expected_id Unused: the ID is part of the page URL.
    @return The series, with the best quality link of each episode.
    """
    query = _query(page_url)
    book_id = query["msdb_book"]
    episodes, missing = [], []
    for index, item in enumerate(_playlist(book_id, query.get("msdb_lang", "en")), 1):
        match = re.search(r"\d+", str(item.get("name", "")))
        number = int(match.group()) if match else index
        link = _best_source(item.get("sources"))
        if link:
            episodes.append(Episode(number, link))
        else:
            missing.append(number)
    if not episodes:
        raise SeriesError("This series has no playable episode.")

    page = http_get(page_url).decode("utf-8", "replace")
    title_match = re.search(r"<h1[^>]*>(.*?)</h1>", page, re.S)
    title = html.unescape(re.sub(r"<[^>]+>", "", title_match.group(1))).strip() if title_match else ""
    return Series(title or f"Series {book_id}", page_url, book_id, sorted(episodes, key=lambda e: e.number),
                  PROVIDER, sorted(missing), {}, SITE_KEY)


def parse_args(argv=None) -> argparse.Namespace:
    """@brief Command-line options."""
    parser = argparse.ArgumentParser(description="Show a DramaFren v2 series: title, episodes, provider.")
    parser.add_argument("target", help="DramaFren v2 URL (https://v2.dramafren.org/?msdb_book=<ID>&msdb_lang=en)")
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
    for warning in (providers.warning(series.provider, series.site), missing_warning(series)):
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
