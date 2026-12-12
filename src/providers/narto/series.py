"""
@file series.py
@brief Finds a series on Narto Drama and reads its episode list.

The watch page of any episode embeds the full episode list (episodeItemsRaw),
with a stream URL (play_url) for each episode, and names the provider
(movieSourceAppName). Stream URLs carry a token that expires. The page may
hold links that already expired (some providers, such as Moviebox, answer 410);
the site's player then asks the page's refresh-source service for a new link,
and so does open_stream here.

Standalone use (see --help):
    python -m src.providers.narto.series <DramaFren or Narto Drama URL>
"""

import argparse
import base64
import html
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from .. import providers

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
    refresh: dict = field(default_factory=dict)  ## Refresh-source settings read from the page (see refresh_link).
    site: str = providers.NARTO  ## Site the series was read from ("narto", "suikora"); its providers are listed per site.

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
        return providers.name(self.provider, self.site)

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
    @brief Finds the series of a DramaFren URL from its GoodShort ID, with the site search.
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


def follow_import(query: str) -> str:
    """
    @brief Finds the series behind a "/search/import" link (the site's provider explorer).

    The site answers with a redirect to the watch page. The request always goes to
    SITE, since the other Narto Drama host asks for a JavaScript cookie check.
    @param query Query string of the link (provider, book_id, title, ...).
    @return Watch page URL of the series.
    """
    request = urllib.request.Request(f"{SITE}/search/import?{query}", headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            target = response.geturl()
    except urllib.error.HTTPError as exc:
        raise SeriesError(f"The site could not open this import link (HTTP {exc.code}).") from exc
    match = re.search(r"/detail/watch/([^/?#]+)", target)
    if not match:
        raise SeriesError("The site found no series for this import link.")
    return watch_url(match.group(1))


def resolve(text: str) -> tuple[str, str | None]:
    """
    @brief Turns what the user typed into a watch page URL.
    @param text A DramaFren URL (with id=...) or a Narto Drama URL
           (watch page or /search/import link).
    @return (watch page URL, expected series ID or None).
    """
    text = text.strip().strip("\"'")
    if not re.match(r"https?://", text):
        raise SeriesError("Paste a DramaFren or Narto Drama URL.")

    parsed = urllib.parse.urlparse(text)
    slug = re.search(r"/detail/(?:watch/)?([^/?#]+)", parsed.path)
    if slug and "narto" in parsed.netloc:
        return watch_url(slug.group(1)), None
    if parsed.path.rstrip("/") == "/search/import" and "narto" in parsed.netloc:
        return follow_import(parsed.query), None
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
    refresh = _refresh_settings(page)
    if not episodes and not (missing and refresh):
        raise SeriesError("This series has no playable episode.")

    title = "Series"
    title_match = re.search(r"<title>(.*?)</title>", page, re.S)
    if title_match:
        title = re.sub(r"\s+Episode\s+\d+.*$", "", html.unescape(title_match.group(1))).strip() or title

    book_id = str(_token_payload(episodes[0].url).get("book", "")) if episodes else ""
    if expected_id and book_id and book_id != expected_id:
        raise SeriesError(f"The site returned another series ({title}) for ID {expected_id}.")
    provider_match = re.search(r'const movieSourceAppName = "([^"]*)"', page)
    return Series(title, page_url, book_id, episodes, provider_match.group(1).lower() if provider_match else "",
                  missing, refresh)


def _page_constant(page: str, name: str):
    """@brief Value of a `const name = "..."` (or true/false) in the page script, or None."""
    match = re.search(rf'const {name} = ("(?:[^"\\]|\\.)*"|true|false)', page)
    return json.loads(match.group(1)) if match else None


def _refresh_settings(page: str) -> dict:
    """@brief Reads what the page's player uses to renew stream links (empty dict if absent)."""
    base, token = _page_constant(page, "refreshSourceBaseUrl"), _page_constant(page, "refreshSourceContextToken")
    if not base or not token:
        return {}
    return {"base": base, "token": token,
            "edge": _page_constant(page, "refreshSourceEdgeBase") or "",
            "use_edge": bool(_page_constant(page, "refreshSourceUseEdge"))}


## HTTP codes of an expired or refused stream link, which a refresh may fix.
REFUSED_CODES = (403, 410)
## Refresh calls are made one at a time, a little apart, like a player would.
_REFRESH_LOCK = threading.Lock()
_REFRESH_GAP = 0.5
_last_refresh = 0.0


def refresh_link(series: Series, episode: Episode, no_cache: bool = False, max_wait: int = 60,
                 stop: threading.Event | None = None) -> bool:
    """
    @brief Asks the site for a new stream link of an episode, as its own player does when a link expired.

    Calls <refreshSourceEdgeBase>/e/rs/detail/watch/<slug>/<ep>/refresh-source
    with the page's context token. When the site asks to wait (HTTP 429 with
    retry_after_seconds, at most max_wait), the call is made once more.
    @param series Series of the episode (its refresh settings come from the page).
    @param episode Episode whose url is replaced by the new link.
    @param no_cache Ask the site to skip its cache of renewed links (what its player
           does when a renewed link is still dead).
    @param max_wait Longest wait accepted when the site asks to come back later, in seconds.
    @param stop When set, a wait is cut short and nothing is renewed.
    @return True when a new, different link was received.
    """
    global _last_refresh
    settings = series.refresh
    if not settings:
        return False
    parts = urllib.parse.urlsplit(settings["base"])
    query = dict(urllib.parse.parse_qsl(parts.query))
    query["rs_ctx"] = settings["token"]
    if no_cache:
        query["no_cache"] = "1"
    path = f"{parts.path.rstrip('/')}/{episode.number}/refresh-source?{urllib.parse.urlencode(query)}"
    if settings["use_edge"] and settings["edge"]:
        url = settings["edge"].rstrip("/") + "/e/rs" + path
    else:
        url = f"{parts.scheme}://{parts.netloc}{path}"
    headers = {"Accept": "application/json", "Referer": f"{SITE}/"}
    for attempt in range(2):
        with _REFRESH_LOCK:
            time.sleep(max(0.0, _last_refresh + _REFRESH_GAP - time.monotonic()))
            _last_refresh = time.monotonic()
            try:
                data = json.loads(http_get(url, headers, timeout=60))
                break
            except urllib.error.HTTPError as exc:
                wait = 0
                if exc.code == 429 and attempt == 0:
                    try:
                        wait = int(json.loads(exc.read()).get("retry_after_seconds", 0))
                    except (ValueError, AttributeError):
                        wait = 0
                if not 0 < wait <= max_wait:
                    return False
            except (OSError, ValueError):
                return False
        if stop is not None and stop.wait(wait + 1):
            return False
        if stop is None:
            time.sleep(wait + 1)
    else:
        return False
    link = data.get("play_url") or data.get("direct_play_url") or ""
    if not data.get("ok") or not link or link == episode.url:
        return False
    episode.url = urllib.parse.urljoin(url, link)
    return True


def open_stream(series: Series, episode: Episode) -> bool:
    """
    @brief Opens an episode stream (first bytes only), renewing its link once if it expired.
    @param series Series of the episode.
    @param episode Episode to open; its url may be replaced by a renewed link.
    @return True for an HLS playlist, False for a plain video file.
    @exception urllib.error.HTTPError When the server still refuses the link.
    """
    try:
        return is_playlist(episode.url)
    except urllib.error.HTTPError as exc:
        if exc.code not in REFUSED_CODES or not refresh_link(series, episode):
            raise
    try:
        return is_playlist(episode.url)
    except urllib.error.HTTPError as exc:
        # The renewed link may come from a stale cache on the site: ask once more without it.
        if exc.code not in REFUSED_CODES or not refresh_link(series, episode, no_cache=True):
            raise
    return is_playlist(episode.url)


## fetch_missing gives up after this many episodes in a row without a link.
FETCH_GIVE_UP = 3


def fetch_missing(series: Series, on_progress=None) -> list:
    """
    @brief Asks the site for the stream links the page left empty, as its player does when an episode is opened.

    Some providers (ShortMax) only fill the links of episodes someone played
    recently; the refresh service gives the others on request. Providers whose
    later episodes are locked (NetShort) get nothing, so the search stops after
    FETCH_GIVE_UP failures in a row.
    @param series Series to complete; episodes that get a link move from missing to episodes.
    @param on_progress Called with (episodes asked, episodes to ask).
    @return Numbers of the episodes that got a link.
    @exception SeriesError When the series is left without any playable episode.
    """
    if not series.missing or not series.refresh:
        return []
    found, failures, asked = [], 0, 0
    for number in list(series.missing):
        if failures >= FETCH_GIVE_UP:
            break
        episode = Episode(number, "")
        asked += 1
        if refresh_link(series, episode):
            series.episodes.append(episode)
            series.missing.remove(number)
            found.append(number)
            failures = 0
        else:
            failures += 1
        if on_progress:
            on_progress(asked, len(series.missing) + len(found))
    series.episodes.sort(key=lambda e: e.number)
    if not series.episodes:
        raise SeriesError("This series has no playable episode: the site gives no stream link for it.")
    return found


def looks_like_playlist(url: str) -> bool:
    """@brief Guess from the URL alone, when the stream cannot be opened: True unless it names an .mp4 file."""
    return ".mp4" not in urllib.parse.urlsplit(url).path.lower()


## Episodes tried by check_access before a series is reported as refused.
CHECK_TRIES = 3


def check_access(series: Series, episodes: list | None = None) -> Episode:
    """
    @brief Makes sure the stream links of a series can be read, before downloading anything.

    Expired links are renewed through the page's refresh service (see
    open_stream). A single dead episode does not block the series: up to
    CHECK_TRIES episodes are tried, and the series is reported at once only
    when all of them are refused, instead of failing episode after episode.
    Only the first bytes of each stream are read.
    @param series Series to check.
    @param episodes Episodes to try, in order (default: all of the series).
    @return The first episode whose link works.
    @exception SeriesError When every episode tried is refused.
    """
    first_error = None
    for episode in (episodes or series.episodes)[:CHECK_TRIES]:
        try:
            open_stream(series, episode)
            return episode
        except urllib.error.HTTPError as exc:
            first_error = first_error or (episode, exc)
    episode, exc = first_error
    if providers.info(series.provider, series.site)["status"] in ("supported", "limited"):
        advice = "Other series from this provider work: this one may be unavailable, or try again later."
    else:
        advice = "This provider is not supported yet; see README.md."
    raise SeriesError(
        f"The {series.provider_name} server refuses the stream link of episode {episode.number} "
        f"(HTTP {exc.code}). {advice}") from exc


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
    return (f"Only {len(series.episodes)} of {series.total} episodes have a stream link on {providers.site_name(series.site)} "
            f"(missing: {format_ranges(series.missing)}). The site did not provide the others, even on "
            f"request, usually because the provider keeps them locked in its app.")


def summary(series: Series) -> str:
    """@brief One plain-text line: title, episode count, provider, status and ID."""
    count = (f"{len(series.episodes)} episodes" if series.complete
             else f"{len(series.episodes)}/{series.total} episodes available")
    return (f"{series.title}: {count}, {series.provider_name} "
            f"[{providers.label(series.provider, series.site)}] (ID {series.book_id or '?'})")


def parse_args(argv=None) -> argparse.Namespace:
    """@brief Command-line options."""
    parser = argparse.ArgumentParser(description="Show a Narto Drama series: title, episodes, provider.")
    parser.add_argument("target", help="DramaFren or Narto Drama URL")
    parser.add_argument("--check", action="store_true", help="also check that the first episode link is readable")
    parser.add_argument("--episodes", action="store_true", help="list the episode stream links")
    parser.add_argument("--no-fetch", action="store_true",
                        help="do not ask the site for the links the page left empty")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    """@brief Command-line entry point with plain text output."""
    args = parse_args(argv)
    try:
        series = load_series(*resolve(args.target))
    except (SeriesError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    if series.missing and not args.no_fetch:
        print(f"Asking the site for {len(series.missing)} missing episode links...")
        try:
            fetch_missing(series)
        except SeriesError as exc:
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
