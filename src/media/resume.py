"""
@file resume.py
@brief Resume file (.info) kept in each episode folder until the series is merged.

The file records the series page, provider, episode count, and for every
episode on disk its file, size and download time. It also holds what went
wrong: the stream URL and ffmpeg errors of each failed episode ("failed"), and
the last problem not tied to one episode, such as refused links or a failed
merge ("last_error"). It lets an interrupted download continue later, and is
the file users attach to an issue.

Standalone use (see --help):
    python -m src.media.resume [--out DIR]     list unfinished downloads
"""

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

from .. import DEFAULT_OUT

## Resume file name, inside out/.temp/<Series>/.
INFO_FILE = ".info"


def episode_path(folder: Path, number: int) -> Path:
    """@brief File name of a downloaded episode."""
    return folder / f"ep_{number:03d}.mp4"


def read_info(folder: Path) -> dict:
    """
    @brief Reads the resume file of an episode folder.
    @return Its content, or an empty dict when missing or unreadable.
    """
    try:
        return json.loads((folder / INFO_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_info(folder: Path, series, completed: dict, errors: dict) -> None:
    """
    @brief Writes the resume file of an episode folder (atomically).
    @param folder Episode folder.
    @param series Series being downloaded (providers.narto.series.Series).
    @param completed Episode number -> {"file", "size", "downloaded"} for episodes on disk.
    @param errors Episode number -> ffmpeg error lines of the last failed attempt.
    """
    urls = {episode.number: episode.url for episode in series.episodes}
    data = _series_fields(series)
    data["episodes"] = {str(n): completed[n] for n in sorted(completed)}
    data["failed"] = {str(n): {"url": urls.get(n, ""), "errors": errors[n]}
                      for n in sorted(errors) if n not in completed}
    _save(folder, data)


def record_error(folder: Path, series, what: str, details: list) -> Path:
    """
    @brief Adds a problem that is not tied to one episode (refused links, failed merge) to the resume file.

    The rest of the file is kept; only "last_error" is replaced.
    @param folder Episode folder (created if needed).
    @param series Series concerned (providers.narto.series.Series).
    @param what Short description, such as "Merge failed".
    @param details Lines that explain it (error messages, URLs).
    @return Path of the resume file, to show to the user.
    """
    existing = read_info(folder)
    data = _series_fields(series)
    data["episodes"] = existing.get("episodes", {})
    data["failed"] = existing.get("failed", {})
    data["last_error"] = {"when": time.strftime("%Y-%m-%d %H:%M:%S"), "what": what, "details": list(details)}
    _save(folder, data)
    return folder / INFO_FILE


def _series_fields(series) -> dict:
    """@brief Fields of the resume file that describe the series itself."""
    return {
        "title": series.title,
        "page_url": series.page_url,
        "site": series.site,
        "provider": series.provider,
        "book_id": series.book_id,
        "total": series.total,
        "missing": list(series.missing),  # Listed by the site without a stream link.
        "updated": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


def _save(folder: Path, data: dict) -> None:
    """@brief Writes the resume file atomically (temporary file, then rename)."""
    folder.mkdir(parents=True, exist_ok=True)
    temporary = folder / (INFO_FILE + ".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(temporary, folder / INFO_FILE)


def unfinished(out_dir: Path) -> list:
    """
    @brief Lists the series whose download was started but not merged.
    @param out_dir Output folder (its .temp subfolder is scanned).
    @return Dicts with folder, title, page_url, site, provider, done, total (0 if unknown) and ignored.
    """
    result = []
    temp = out_dir / ".temp"
    for folder in sorted(temp.iterdir()) if temp.is_dir() else []:
        if not folder.is_dir():
            continue
        info = read_info(folder)
        done = sum(1 for f in folder.glob("ep_*.mp4") if re.fullmatch(r"ep_\d+", f.stem))
        result.append({"folder": folder, "title": info.get("title", folder.name),
                       "page_url": info.get("page_url", ""), "provider": info.get("provider", ""),
                       "site": info.get("site", "narto"),
                       "done": done, "total": int(info.get("total", 0)),
                       "ignored": bool(info.get("ignored"))})
    return result


def set_ignored(folder: Path, ignored: bool = True) -> None:
    """
    @brief Marks an unfinished download so that it is no longer offered for resume at startup.

    The download stays listed and /resume can still continue it. The flag is
    dropped as soon as the download runs again (write_info rewrites the file).
    @param folder Episode folder holding the .info file.
    @param ignored True to ignore, False to offer it again.
    """
    data = read_info(folder)
    if not data:
        return
    if ignored:
        data["ignored"] = True
    else:
        data.pop("ignored", None)
    _save(folder, data)


def parse_args(argv=None) -> argparse.Namespace:
    """@brief Command-line options."""
    parser = argparse.ArgumentParser(description="List the downloads that were started but not merged.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="output folder (default: ./out)")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    """@brief Command-line entry point: prints the unfinished downloads."""
    args = parse_args(argv)
    items = unfinished(args.out)
    if not items:
        print("No unfinished download.")
    for item in items:
        total = f"/{item['total']}" if item["total"] else ""
        ignored = "  [ignored]" if item["ignored"] else ""
        print(f"{item['title']}: {item['done']}{total} episodes{ignored}  {item['page_url'] or '(no .info)'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
