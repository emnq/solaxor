"""
@file series.py
@brief Finds a series on Narto Drama and reads its episode list.

The watch page of any episode embeds the full episode list (episodeItemsRaw),
with an HLS stream URL (play_url) for each episode, and names the provider
(movieSourceAppName). Stream URLs carry a token that expires, so the page must
be loaded again before each download session.

Standalone use (see --help):
    python -m src.narto.series <DramaFren URL or series ID, or Narto Drama URL>
"""

import argparse
import base64
import html
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from . import providers

SITE = "https://edge.narto-drama.com"
LANG = "en-US"
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")


class SeriesError(Exception):
    """@brief Raised when a series cannot be found or read."""


@dataclass
class Episode:
    """@brief One episode: its number and its HLS stream URL."""
    number: int
    url: str


@dataclass
class Series:
    """@brief A series as read from its watch page."""
    title: str
    page_url: str
    book_id: str
    episodes: list = field(default_factory=list)
    provider: str = ""  ## Source app named by the page (movieSourceAppName), e.g. "goodshort".
    missing: list = field(default_factory=list)  ## Episode numbers listed without a stream link.

    @property
    def total(self) -> int:
        """@brief Number of episodes of the series, including those without a stream link."""
        return len(self.episodes) + len(self.missing)

    @property
    def complete(self) -> bool:
        """@brief True when every episode has a stream link."""
        return not self.missing

    @property
    def provider_name(self) -> str:
        """@brief Display name of the provider."""
        return providers.name(self.provider)

    @property
    def folder_name(self) -> str:
        """@brief Title made safe for a Windows file or folder name."""
        name = re.sub(r'[\\/:*?"<>|]', "", self.title).strip().rstrip(".")
        return name or "Series"


def http_get(url: str, headers: dict | None = None, timeout: int = 30, limit: int | None = None) -> bytes:
    """
    @brief Downloads a URL with a browser User-Agent.
    @param url URL to fetch.
    @param headers Extra request headers.
    @param timeout Timeout in seconds.
    @param limit Read at most this many bytes (None: the whole body).
    @return Response body.
    """
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read() if limit is None else response.read(limit)


def is_playlist(url: str) -> bool:
    """
    @brief Tells an HLS playlist from a plain video file, by reading the first bytes of the stream.

    Most providers serve HLS playlists (.m3u8); some, such as NetShort, serve
    plain MP4 files, which ffmpeg must read without the HLS-only options.
    @param url Stream URL of an episode.
    @return True for an HLS playlist.
    @exception urllib.error.HTTPError When the server refuses the link.
    """
    return http_get(url, timeout=20, limit=64).lstrip(b"\xef\xbb\xbf \r\n\t").startswith(b"#EXTM3U")


def watch_url(slug: str) -> str:
    """@brief Watch page of episode 1 of a series, from its URL slug."""
    return f"{SITE}/detail/watch/{slug}/1?lang={LANG}"


def search_by_id(book_id: str) -> str:
    """
    @brief Finds a series from its GoodShort ID with the site search.
    @param book_id DramaFren series ID (the id= of a DramaFren URL).
    @return Watch page URL of the series.
    """
    query = urllib.parse.urlencode({"q": book_id, "limit": 10, "lang": LANG})
    data = json.loads(http_get(f"{SITE}/search?{query}", {"X-Requested-With": "XMLHttpRequest"}))
    items = data.get("items") or []
    if not items:
        raise SeriesError(f"No series found for ID {book_id}.")
    best = max(items, key=lambda item: item.get("_score", 0))
    match = re.search(r"/detail/watch/([^/?#]+)", best.get("url", ""))
    if not match:
        raise SeriesError(f"Unexpected search result for ID {book_id}.")
    return watch_url(match.group(1))


def resolve(text: str) -> tuple[str, str | None]:
    """
    @brief Turns what the user typed into a watch page URL.
    @param text A DramaFren URL (with id=...), a DramaFren series ID or a Narto Drama URL.
    @return (watch page URL, expected series ID or None).
    """
    text = text.strip().strip("\"'")
    if re.fullmatch(r"\d{5,}", text):
        return search_by_id(text), text
    if not re.match(r"https?://", text):
        raise SeriesError("Paste a DramaFren URL or series ID, or a Narto Drama URL.")

    parsed = urllib.parse.urlparse(text)
    slug = re.search(r"/detail/(?:watch/)?([^/?#]+)", parsed.path)
    if slug and "narto" in parsed.netloc:
        return watch_url(slug.group(1)), None
    book_id = (urllib.parse.parse_qs(parsed.query).get("id") or [""])[0]
    if re.fullmatch(r"\d{5,}", book_id):
        return search_by_id(book_id), book_id
    raise SeriesError("This link has no series in it. Copy the link of an episode page.")


def _token_payload(play_url: str) -> dict:
    """@brief Decodes the JSON payload of a proxy stream URL (empty dict if unknown)."""
    match = re.search(r"/e/m/([A-Za-z0-9_-]+)\.", play_url)
    if not match:
        return {}
    data = match.group(1) + "=" * (-len(match.group(1)) % 4)
    try:
        return json.loads(base64.urlsafe_b64decode(data))
    except ValueError:
        return {}


def load_series(page_url: str, expected_id: str | None = None) -> Series:
    """
    @brief Reads the title and episode list from a watch page.
    @param page_url Watch page URL.
    @param expected_id Series ID the page must match, if known.
    @return The series.
    """
    page = http_get(page_url).decode("utf-8", "replace")
    match = re.search(r"const episodeItemsRaw = (\[.*?\]);\s*\n", page, re.S)
    if not match:
        raise SeriesError("Episode list not found on the page. The site may have changed.")
    items = json.loads(match.group(1))
    episodes = sorted((Episode(int(i["number"]), i["play_url"]) for i in items if i.get("play_url")),
                      key=lambda e: e.number)
    # Some providers only give the first episodes (the others are locked in their app):
    # the page lists them with an empty play_url.
    missing = sorted(int(i["number"]) for i in items if not i.get("play_url"))
    if not episodes:
        raise SeriesError("This series has no playable episode.")

    title = "Series"
    title_match = re.search(r"<title>(.*?)</title>", page, re.S)
    if title_match:
        title = re.sub(r"\s+Episode\s+\d+.*$", "", html.unescape(title_match.group(1))).strip() or title

    book_id = str(_token_payload(episodes[0].url).get("book", ""))
    if expected_id and book_id and book_id != expected_id:
        raise SeriesError(f"The site returned another series ({title}) for ID {expected_id}.")
    provider_match = re.search(r'const movieSourceAppName = "([^"]*)"', page)
    return Series(title, page_url, book_id, episodes, provider_match.group(1).lower() if provider_match else "",
                  missing)


def check_access(series: Series, episode: Episode | None = None) -> None:
    """
    @brief Makes sure the stream links of a series can be read, before downloading anything.

    Some providers give links that only work inside the site's own player (for
    example, short-lived tokens the page refreshes through a private API). Such
    series are reported at once instead of failing episode after episode.
    @param series Series to check.
    @param episode Episode whose stream is opened (default: the first one); only its first bytes are read.
    @exception SeriesError When the server refuses the link.
    """
    episode = episode or series.episodes[0]
    try:
        is_playlist(episode.url)
    except urllib.error.HTTPError as exc:
        raise SeriesError(
            f"The {series.provider_name} server refuses the stream link of episode {episode.number} "
            f"(HTTP {exc.code}). "
            f"This provider is not supported yet; see README.md.") from exc


def playlist_duration(url: str) -> float | None:
    """@brief Total duration of an HLS media playlist in seconds, or None if unknown (or not a playlist)."""
    try:
        data = http_get(url, timeout=20, limit=4 * 1024 * 1024)  # Playlists are small; never read a whole video.
    except OSError:
        return None
    if not data.lstrip(b"\xef\xbb\xbf \r\n\t").startswith(b"#EXTM3U"):
        return None
    text = data.decode("utf-8", "replace")
    total = sum(float(d) for d in re.findall(r"#EXTINF:([\d.]+)", text))
    return total or None


def format_ranges(numbers) -> str:
    """@brief Writes episode numbers compactly, such as 1-3, 7, 9-12."""
    parts, numbers = [], sorted(numbers)
    start = previous = None
    for n in numbers + [None]:
        if start is not None and n == previous + 1:
            previous = n
            continue
        if start is not None:
            parts.append(str(start) if start == previous else f"{start}-{previous}")
        start = previous = n
    return ", ".join(parts)


def missing_warning(series: Series) -> str:
    """@brief Warning for a series whose page gives no stream link for some episodes ("" if complete)."""
    if series.complete:
        return ""
    return (f"Only {len(series.episodes)} of {series.total} episodes have a stream link on Narto Drama "
            f"(missing: {format_ranges(series.missing)}). The site does not provide the others, "
            f"usually because the provider keeps them locked in its app.")


def summary(series: Series) -> str:
    """@brief One plain-text line: title, episode count, provider, status and ID."""
    count = (f"{len(series.episodes)} episodes" if series.complete
             else f"{len(series.episodes)}/{series.total} episodes available")
    return (f"{series.title}: {count}, {series.provider_name} "
            f"[{providers.label(series.provider)}] (ID {series.book_id or '?'})")


def parse_args(argv=None) -> argparse.Namespace:
    """@brief Command-line options."""
    parser = argparse.ArgumentParser(description="Show a Narto Drama series: title, episodes, provider.")
    parser.add_argument("target", help="DramaFren URL or series ID, or Narto Drama URL")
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
    for warning in (providers.warning(series.provider), missing_warning(series)):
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
