"""
@file download.py
@brief Downloads the episodes of a series with ffmpeg, several at a time.

Each episode's HLS stream is copied into out/.temp/<Series>/ep_NNN.mp4 (through
a per-process .part file), decrypting it when it is AES-128 encrypted. The
resume file (.info) is updated after each episode.

Standalone use (see --help):
    python -m src.media.download <DramaFren URL or series ID, or Narto Drama URL> [--out DIR] [--workers N] [--retries N] [--info]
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
from ..narto import providers
from ..narto.series import (Episode, Series, SeriesError, check_access, is_playlist, load_series, missing_warning,
                            playlist_duration, resolve, summary)
from .ffmpeg import input_options, kill_with_parent, media_duration
from .resume import INFO_FILE, episode_path, read_info, record_error, write_info

## Episodes downloaded at the same time.
WORKERS = 4
## Attempts per episode before giving up.
RETRIES = 3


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
        self.started = time.monotonic()

    def fraction(self) -> float:
        """@brief Overall progress, from 0 to 1."""
        with self.lock:
            return (self.done + len(self.failed) + sum(self.partial.values())) / max(1, self.total)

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

    def work(episode: Episode):
        dest = episode_path(folder, episode.number)
        try:
            playlist = is_playlist(episode.url)
        except OSError:
            playlist = True  # Unknown: ffmpeg reports the real problem below.
        duration = playlist_duration(episode.url) if playlist else media_duration(episode.url)

        def update(seconds, size):
            with progress.lock:
                if duration:
                    progress.partial[episode.number] = min(seconds / duration, 0.99)
                progress.running_bytes[episode.number] = size

        ok = False
        errors = []
        for _ in range(retries):
            if stop.is_set():
                break
            ok = download_episode(episode, dest, update, stop, errors, playlist)
            # A refused link (expired token) stays refused: retrying only wastes time.
            if ok or any("403" in line for line in errors):
                break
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
    return sorted(progress.failed)


def parse_args(argv=None) -> argparse.Namespace:
    """@brief Command-line options."""
    parser = argparse.ArgumentParser(description="Download every episode of a Narto Drama series.")
    parser.add_argument("target", help="DramaFren URL or series ID, or Narto Drama URL")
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
    folder = args.out / ".temp" / series.folder_name
    print(summary(series))
    for warning in (providers.warning(series.provider), missing_warning(series)):
        if warning:
            print(f"Warning: {warning}")
    missing = [e for e in series.episodes if not episode_path(folder, e.number).exists()]
    try:
        if missing:
            check_access(series, missing[0])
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
