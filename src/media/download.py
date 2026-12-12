"""
@file download.py
@brief Downloads the episodes of a series with ffmpeg, several at a time.

Each episode's HLS stream is copied into out/.temp/<Series>/ep_NNN.mp4 (through
a per-process .part file), decrypting it when it is AES-128 encrypted. The
resume file (.info) is updated after each episode.

Standalone use (see --help):
    python -m src.media.download <DramaFren, Narto Drama or Suikora URL> [--out DIR] [--workers N] [--retries N] [--info]
"""

import argparse
import os
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .. import DEFAULT_OUT, report_hint
from ..providers import providers
from ..providers.narto.series import (Episode, Series, SeriesError, check_access, fetch_missing, looks_like_playlist,
                            missing_warning, open_stream, playlist_duration, refresh_link, summary)
from ..sites import load_series, resolve
from .ffmpeg import input_options, kill_with_parent, media_duration
from .resume import INFO_FILE, episode_path, read_info, record_error, write_info

## Episodes downloaded at the same time.
WORKERS = 4
## Attempts per episode before giving up.
RETRIES = 3
## Extra rounds for episodes whose link is still refused after renewal (see download_all).
LATE_ROUNDS = 2
## Longest cooldown accepted from the site in those rounds, in seconds.
LATE_MAX_WAIT = 200


class Progress:
    """
    @brief Thread-safe download state, read by the interface to draw its bar.
    """

    def __init__(self, total: int):
        self.lock = threading.Lock()
        self.total = total
        self.done = 0           ## Episodes finished (including skipped ones).
        self.skipped = 0        ## Episodes already on disk before this run.
        self.failed = []        ## Episode numbers that could not be downloaded.
        self.errors = {}        ## Episode number -> ffmpeg error lines of its last attempt.
        self.partial = {}       ## Episode number -> fraction done, for running episodes.
        self.running_bytes = {}  ## Episode number -> bytes written so far.
        self.bytes = 0          ## Bytes of episodes finished during this run.
        self.status = ""        ## What the download is waiting for, shown next to the bar ("" when nothing).
        self.started = time.monotonic()

    def fraction(self) -> float:
        """@brief Overall progress, from 0 to 1. Failed episodes do not count: they are not on disk."""
        with self.lock:
            return (self.done + sum(self.partial.values())) / max(1, self.total)

    def downloaded_bytes(self) -> int:
        """@brief Bytes downloaded during this run."""
        with self.lock:
            return self.bytes + sum(self.running_bytes.values())


def download_episode(episode: Episode, dest: Path, on_progress=None, stop: threading.Event | None = None,
                     error_out: list | None = None, playlist: bool = True) -> bool:
    """
    @brief Downloads one episode into an MP4 file with ffmpeg.
    @param episode Episode to download.
    @param dest Final MP4 path; a .part file is used until ffmpeg succeeds.
    @param on_progress Called with (seconds written, bytes written).
    @param stop When set, ffmpeg is stopped.
    @param error_out Receives the ffmpeg error lines on failure (replaced at each call).
    @param playlist True when the stream is an HLS playlist, False for a plain video file.
    @return True on success.
    """
    # One temporary name per process, so two runs never write the same file.
    part = dest.with_name(f"{dest.stem}.{os.getpid()}.part.mp4")
    command = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
               *input_options(playlist), "-i", episode.url,
               "-c", "copy", "-bsf:a", "aac_adtstoasc", "-movflags", "+faststart",
               "-progress", "pipe:1", "-nostats", "-f", "mp4", str(part)]
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors, text=True)
        kill_with_parent(process)
        seconds, size = 0.0, 0
        for line in process.stdout:
            if stop is not None and stop.is_set():
                process.kill()
                break
            key, _, value = line.strip().partition("=")
            if key == "out_time_us" and value.isdigit():
                seconds = int(value) / 1e6
            elif key == "total_size" and value.isdigit():
                size = int(value)
            elif key == "progress" and on_progress:
                on_progress(seconds, size)
        process.wait()
        errors.seek(0)
        lines = [l.strip() for l in errors.read().decode("utf-8", "replace").splitlines() if l.strip()]
    if process.returncode == 0 and part.exists() and part.stat().st_size > 0:
        os.replace(part, dest)
        return True
    part.unlink(missing_ok=True)
    if error_out is not None:
        error_out[:] = lines or [f"ffmpeg exited with code {process.returncode}"]
    return False


def download_all(series: Series, folder: Path, progress: Progress, stop: threading.Event | None = None,
                 workers: int | None = None, retries: int | None = None) -> list:
    """
    @brief Downloads every missing episode of a series, several at a time.
    @param series Series to download.
    @param folder Folder that receives ep_NNN.mp4 files.
    @param progress Shared state updated while downloading.
    @param stop When set, no new episode is started and running ones stop.
    @param workers Episodes downloaded at the same time (default WORKERS).
    @param retries Attempts per episode (default RETRIES).
    @return Numbers of the episodes that failed.
    """
    folder.mkdir(parents=True, exist_ok=True)
    stop = stop or threading.Event()
    workers = workers or WORKERS
    retries = retries or RETRIES

    # Leftovers of an interrupted run (a file still open elsewhere is left alone).
    for stale in folder.glob("*.part.mp4"):
        try:
            stale.unlink()
        except OSError:
            pass

    # Episodes already on disk, from the resume file of an earlier run.
    known = read_info(folder).get("episodes", {})
    completed = {}

    def save_info():
        """Writes .info; called with progress.lock held."""
        write_info(folder, series, completed, progress.errors)

    def work(episode: Episode, late: bool = False):
        dest = episode_path(folder, episode.number)
        if late:
            # The site renews a dead link only after its cooldown: wait for it, skip its cache.
            with progress.lock:
                progress.status = f"asking the site for a new link of episode {episode.number}"
            refresh_link(series, episode, no_cache=True, max_wait=LATE_MAX_WAIT, stop=stop)
            with progress.lock:
                progress.status = ""
        try:
            playlist = open_stream(series, episode)  # Renews the link if it expired.
        except OSError:
            playlist = looks_like_playlist(episode.url)  # Unknown: ffmpeg reports the real problem below.
        duration = playlist_duration(episode.url) if playlist else media_duration(episode.url)

        def update(seconds, size):
            with progress.lock:
                if duration:
                    progress.partial[episode.number] = min(seconds / duration, 0.99)
                progress.running_bytes[episode.number] = size

        ok = False
        errors = []
        renewed = False
        for _ in range(retries):
            if stop.is_set():
                break
            ok = download_episode(episode, dest, update, stop, errors, playlist)
            if ok:
                break
            # HLS options given to a plain video file: ffmpeg refuses them, retry without.
            if playlist and any("Option not found" in line or "allowed_extensions" in line for line in errors):
                playlist = False
                continue
            # A refused link (expired token) stays refused: renew it once, else stop retrying.
            # ffmpeg names 410 "4XX Client Error".
            if any(code in line for line in errors for code in ("403", "410", "4XX")):
                if renewed or not refresh_link(series, episode):
                    break
                renewed = True
        with progress.lock:
            progress.partial.pop(episode.number, None)
            progress.running_bytes.pop(episode.number, None)
            if ok:
                size = dest.stat().st_size
                progress.done += 1
                progress.bytes += size
                progress.errors.pop(episode.number, None)
                completed[episode.number] = {"file": dest.name, "size": size,
                                             "downloaded": time.strftime("%Y-%m-%d %H:%M:%S")}
            else:
                progress.failed.append(episode.number)
                progress.errors[episode.number] = list(errors)
            save_info()

    pending = []
    for episode in series.episodes:
        dest = episode_path(folder, episode.number)
        size = dest.stat().st_size if dest.exists() else 0
        entry = known.get(str(episode.number))
        # A file whose size differs from the one recorded is damaged: download it again.
        if size > 0 and (entry is None or entry.get("size") == size):
            progress.done += 1
            progress.skipped += 1
            completed[episode.number] = entry or {"file": dest.name, "size": size, "downloaded": ""}
        else:
            dest.unlink(missing_ok=True)
            pending.append(episode)
    with progress.lock:
        save_info()

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(work, pending))

    # Links the site renewed into a dead link (it happens with Moviebox) usually work
    # once its cooldown is over: give those episodes a few more chances, one at a time.
    by_number = {episode.number: episode for episode in series.episodes}
    for _ in range(LATE_ROUNDS):
        refused = [n for n in sorted(progress.failed)
                   if any(code in line for line in progress.errors.get(n, []) for code in ("403", "410", "4XX"))]
        if not refused or stop.is_set():
            break
        for number in refused:
            if stop.is_set():
                break
            with progress.lock:
                progress.failed.remove(number)
            work(by_number[number], late=True)
    return sorted(progress.failed)


def parse_args(argv=None) -> argparse.Namespace:
    """@brief Command-line options."""
    parser = argparse.ArgumentParser(description="Download every episode of a series (Narto Drama, DramaFren or Suikora).")
    parser.add_argument("target", help="DramaFren, Narto Drama or Suikora URL")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT,
                        help="output folder; episodes go to OUT/.temp/<Series>/ (default: ./out)")
    parser.add_argument("--workers", type=int, default=WORKERS, help=f"parallel downloads (default {WORKERS})")
    parser.add_argument("--retries", type=int, default=RETRIES, help=f"attempts per episode (default {RETRIES})")
    parser.add_argument("--info", action="store_true", help="only show the series and check its first link")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    """@brief Command-line entry point with plain text output."""
    args = parse_args(argv)
    try:
        series = load_series(*resolve(args.target))
    except (SeriesError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    if series.missing:
        print(f"Asking the site for {len(series.missing)} missing episode links...")
        try:
            fetch_missing(series)
        except SeriesError as exc:
            print(exc, file=sys.stderr)
            return 1
    folder = args.out / ".temp" / series.folder_name
    print(summary(series))
    for warning in (providers.warning(series.provider, series.site), missing_warning(series)):
        if warning:
            print(f"Warning: {warning}")
    missing = [e for e in series.episodes if not episode_path(folder, e.number).exists()]
    try:
        if missing and len(missing) == len(series.episodes):  # Nothing on disk yet: check before starting.
            check_access(series, missing)
    except SeriesError as exc:
        path = record_error(folder, series, "Stream links refused", [str(exc), f"URL: {missing[0].url}"])
        print(f"{exc}\n{report_hint(path)}", file=sys.stderr)
        return 1
    if args.info:
        return 0
    print(f"Downloading to {folder}")
    progress = Progress(len(series.episodes))
    worker = threading.Thread(target=download_all, daemon=True,
                              args=(series, folder, progress, None, args.workers, args.retries))
    worker.start()
    while worker.is_alive():
        worker.join(1)
        print(f"\r{progress.fraction() * 100:5.1f}%  {progress.done}/{progress.total}", end="", flush=True)
    print()
    if progress.failed:
        print(f"Failed episodes: {', '.join(map(str, sorted(progress.failed)))}\n{report_hint(folder / INFO_FILE)}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
