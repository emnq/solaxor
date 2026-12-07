"""
@file merge.py
@brief Merges the downloaded episodes of a series into one MP4 file.

The episodes (ep_NNN.mp4) are joined in numeric order with the ffmpeg concat
demuxer, into a temporary file that is renamed only when ffmpeg succeeds, so
an interrupted merge never looks finished. Stream copy is tried first; if it
fails, the merge is redone with re-encoding. On success the episode folder is
deleted, together with its parent (.temp) when it is left empty.

Standalone use (see --help):
    python -m src.media.merge <episode folder> <output .mp4> [--reencode] [--keep]
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .. import report_hint
from .ffmpeg import kill_with_parent, media_duration

COPY_OPTIONS = ["-c", "copy"]
REENCODE_OPTIONS = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "aac", "-b:a", "160k"]


def episode_files(folder: Path) -> list:
    """@brief Episode files of a folder, sorted by episode number."""
    files = [f for f in folder.glob("ep_*.mp4") if re.fullmatch(r"ep_\d+", f.stem) and f.stat().st_size > 0]
    return sorted(files, key=lambda f: int(f.stem[3:]))


def _run_ffmpeg(list_path: Path, output: Path, codec_options: list, total: float, on_progress,
                errors: list | None = None) -> bool:
    """
    @brief Runs one concat pass and reports its progress.
    @param errors Receives the ffmpeg error lines when the pass fails.
    @return True when ffmpeg succeeded.
    """
    command = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y",
               "-f", "concat", "-safe", "0", "-i", str(list_path),
               *codec_options, "-movflags", "+faststart",
               "-progress", "pipe:1", "-nostats", "-f", "mp4", str(output)]
    with tempfile.TemporaryFile() as stderr:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=stderr, text=True)
        kill_with_parent(process)
        for line in process.stdout:
            key, _, value = line.strip().partition("=")
            if key == "out_time_us" and value.isdigit() and total and on_progress:
                on_progress(min(int(value) / 1e6 / total, 1.0))
        process.wait()
        stderr.seek(0)
        lines = [l.strip() for l in stderr.read().decode("utf-8", "replace").splitlines() if l.strip()]
    ok = process.returncode == 0 and output.exists() and output.stat().st_size > 0
    if not ok and errors is not None:
        errors.extend(lines or [f"ffmpeg exited with code {process.returncode}"])
    return ok


def merge(folder: Path, output: Path, on_progress=None, on_mode=None,
          force_reencode: bool = False, keep: bool = False, errors: list | None = None) -> bool:
    """
    @brief Merges every episode of a folder into one MP4, then deletes the folder.
    @param folder Folder holding ep_NNN.mp4 files.
    @param output Final MP4 path.
    @param on_progress Called with the fraction done (0 to 1).
    @param on_mode Called with "copy" or "re-encode" when a pass starts.
    @param force_reencode Skip the stream-copy pass and re-encode directly.
    @param keep Keep the episode folder after a successful merge.
    @param errors Receives a description of each failed pass.
    @return True on success.
    """
    files = episode_files(folder)
    if not files:
        if errors is not None:
            errors.append(f"No ep_NNN.mp4 file in {folder}")
        return False
    total = sum(media_duration(f) for f in files)

    list_path = folder / "concat_list.txt"
    list_path.write_text("".join(f"file '{f.name}'\n" for f in files), encoding="utf-8")
    output.parent.mkdir(parents=True, exist_ok=True)
    partial = output.with_name(output.stem + ".merging.mp4")

    ok = False
    passes = [("copy", COPY_OPTIONS), ("re-encode", REENCODE_OPTIONS)]
    for mode, options in passes[1:] if force_reencode else passes:
        if on_mode:
            on_mode(mode)
        if on_progress:
            on_progress(0.0)
        failure = []
        ok = _run_ffmpeg(list_path, partial, options, total, on_progress, failure)
        if ok:
            break
        if errors is not None:
            errors.append(f"[{mode}] pass failed:")
            errors.extend(f"    {line}" for line in failure)
    list_path.unlink(missing_ok=True)
    if not ok:
        partial.unlink(missing_ok=True)
        return False

    os.replace(partial, output)
    if keep:
        return True
    shutil.rmtree(folder, ignore_errors=True)
    try:
        folder.parent.rmdir()  # Only succeeds when .temp is empty.
    except OSError:
        pass
    return True


def parse_args(argv=None) -> argparse.Namespace:
    """@brief Command-line options."""
    parser = argparse.ArgumentParser(description="Merge ep_NNN.mp4 files into one MP4.")
    parser.add_argument("folder", type=Path, help="folder holding the ep_NNN.mp4 files")
    parser.add_argument("output", type=Path, help="merged MP4 file to create")
    parser.add_argument("--reencode", action="store_true",
                        help="re-encode instead of trying a stream copy first (slower)")
    parser.add_argument("--keep", action="store_true", help="keep the episode files after merging")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    """@brief Command-line entry point."""
    args = parse_args(argv)
    if not args.folder.is_dir() or not episode_files(args.folder):
        print(f"No ep_NNN.mp4 file in {args.folder}", file=sys.stderr)
        return 1
    errors = []
    ok = merge(args.folder, args.output, force_reencode=args.reencode, keep=args.keep, errors=errors,
               on_progress=lambda f: print(f"\r{f * 100:5.1f}%", end="", flush=True),
               on_mode=lambda m: print(f"{m}..."))
    print()
    if ok:
        print(f"Saved {args.output}")
        return 0
    print("Merge failed:")
    print("\n".join(errors))
    info = args.folder / ".info"
    if info.exists():
        print(report_hint(info))
    return 1


if __name__ == "__main__":
    sys.exit(main())
