#!/usr/bin/env python3
"""
@file run.py
@brief Interactive downloader: paste a DramaFren, Narto Drama or Suikora URL; get one MP4 per series.

Double-click this file to open it in a terminal. For each series it shows the
title and the number of episodes, downloads the episodes into
out/.temp/<Series>/ with a progress bar, then merges them into out/<Series>.mp4
and deletes the episodes. A series already in out/ is not downloaded again,
and an interrupted download resumes where it stopped.

Command line (see --help):
    run.py                         interactive prompt
    run.py <URL> [...]             process these series, then exit
    run.py --out D:/Videos --workers 6
"""

import argparse
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from src import ISSUES_URL, shown_path  # noqa: E402
from src.media import download as dl  # noqa: E402
from src.media import ffmpeg  # noqa: E402
from src.media import merge as mg  # noqa: E402
from src.media import resume as info_file  # noqa: E402
from src.providers import providers  # noqa: E402
from src.providers.narto import series as narto  # noqa: E402
from src import sites  # noqa: E402
from src.ui import terminal as ui  # noqa: E402

OUT = ROOT / "out"
TEMP = OUT / ".temp"
APP_NAME = "Solaxor"
HINT = "Paste a DramaFren, Narto Drama or Suikora URL  ·  /help"

## Options from the command line, set by main().
OPTIONS = argparse.Namespace(workers=dl.WORKERS, retries=dl.RETRIES, reencode=False)


def parse_args(argv=None) -> argparse.Namespace:
    """@brief Command-line options."""
    parser = argparse.ArgumentParser(
        description=f"{APP_NAME}: download a whole series and merge it into one MP4.")
    parser.add_argument("targets", nargs="*", metavar="URL",
                        help="DramaFren, Narto Drama or Suikora URL to process before exiting "
                             "(no prompt). Without any, the prompt opens.")
    parser.add_argument("--out", type=Path, default=None,
                        help="output folder (default: the out folder next to run.py); "
                             "episodes go to OUT/.temp/<Series>/")
    parser.add_argument("--workers", type=int, default=dl.WORKERS,
                        help=f"episodes downloaded at the same time (default {dl.WORKERS})")
    parser.add_argument("--retries", type=int, default=dl.RETRIES,
                        help=f"attempts per episode (default {dl.RETRIES})")
    parser.add_argument("--reencode", action="store_true",
                        help="re-encode when merging instead of trying a stream copy first")
    return parser.parse_args(argv)


def welcome() -> None:
    """@brief Shows the welcome box."""
    ui.write("\n")
    # Default folder: shown relative, as "<folder of run.py>/out/"; a --out path is shown in full.
    shown_out = f"{ROOT.name}/out/" if OPTIONS.out is None else str(OUT)
    width = min(max(64, len(shown_out) + 13), ui.columns() - 1)
    ui.box([
        f"{ui.ACCENT}✻{ui.RESET} Welcome to {ui.BOLD}{APP_NAME}{ui.RESET}!",
        "",
        f"  {ui.GREY}{ui.ITALIC}/help for help, /out to open the output folder{ui.RESET}",
        "",
        f"  {ui.GREY}out: {shown_out}{ui.RESET}",
    ], width)
    ui.blank()
    ui.write(f" {ui.GREY}Tips for getting started:{ui.RESET}\n\n")
    ui.write(f" {ui.GREY}1. Copy the URL of any episode on DramaFren, Narto Drama or Suikora{ui.RESET}\n")
    ui.write(f" {ui.GREY}2. Paste it below (right-click or ctrl+v) and press Enter{ui.RESET}\n")
    ui.write(f" {ui.GREY}3. The whole series ends up in out\\ as one video{ui.RESET}\n\n")
    show_unfinished(quiet=True)


def tested_tag(provider: str, site: str = providers.NARTO) -> str:
    """
    @brief Coloured label with the status of a provider (see providers.json).
    @param provider Provider name as given by the site (e.g. "goodshort").
    @param site Site key the provider belongs to ("narto", "suikora").
    @return "[✓ tested DATE]" in green, "[✓ limited DATE · free episodes only]" in yellow, "[✗ failed DATE]" or "[DRM]" in red, "[untested]" in yellow.
    """
    info = providers.info(provider, site)
    if info["status"] == "supported":
        return f"{ui.GREEN}[✓ tested {info['tested']}]{ui.RESET}"
    if info["status"] == "limited":
        return f"{ui.YELLOW}[✓ limited {info['tested']} · {info['limit']}]{ui.RESET}"
    if info["status"] == "failing":
        return f"{ui.RED}[✗ failed {info['tested']}]{ui.RESET}"
    if info["status"] == "drm":
        return f"{ui.RED}[DRM]{ui.RESET}"
    return f"{ui.YELLOW}[untested]{ui.RESET}"


def show_unfinished(quiet: bool = False) -> list:
    """
    @brief Lists the downloads that were started but not merged (out/.temp).
    @param quiet Startup notice: print nothing when there are none, and only count
           the ignored ones (see /ignore) instead of listing them.
    @return The list from info_file.unfinished.
    """
    items = info_file.unfinished(OUT)
    shown = [(i, item) for i, item in enumerate(items, 1) if not (quiet and item["ignored"])]
    if not items:
        if not quiet:
            ui.bullet(f"{ui.GREY}No unfinished download.{ui.RESET}")
            ui.blank()
        return items
    if not shown:
        # Only ignored downloads: a muted line, so they are not forgotten entirely.
        ui.bullet(f"{ui.GREY}Unfinished downloads: {len(items)} ignored · /ignore lists them{ui.RESET}", ui.GREY)
        ui.blank()
        return items
    ui.bullet(f"{ui.YELLOW}Unfinished downloads{ui.RESET}", ui.YELLOW)
    for index, item in shown:
        count = f"{item['done']}/{item['total']}" if item["total"] else f"{item['done']}"
        provider = f" · {providers.name(item['provider'], item['site'])}" if item["provider"] else ""
        note = "" if item["page_url"] else f"{ui.GREY} · no .info, paste its link to resume{ui.RESET}"
        if item["ignored"]:
            note += f"{ui.GREY} · ignored{ui.RESET}"
        ui.detail(f"{ui.ACCENT_LIGHT}{index}.{ui.RESET} {item['title']}{ui.GREY}  {count} episodes{provider}{ui.RESET}{note}")
    hidden = len(items) - len(shown)
    if hidden:
        ui.detail(f"{ui.GREY}+ {hidden} ignored · /ignore alone lists all{ui.RESET}")
    ui.detail(f"{ui.GREY}/resume [n] to continue · /ignore [n] to hide one · /discard [n] to delete the episodes{ui.RESET}")
    ui.blank()
    return items


def ignore(argument: str) -> None:
    """
    @brief /ignore [n]: hides an unfinished download from the startup notice, or shows it again.

    The mark is kept in its .info file. An ignored download is skipped by
    /resume alone but /resume n still continues it, and downloading it again
    clears the mark.
    @param argument Number from the list; without it, the list is shown.
    """
    if not argument:
        show_unfinished()
        return
    for item in pick_unfinished(argument):
        if not item["page_url"]:
            ui.bullet(f"{ui.YELLOW}{item['title']}: no .info file to keep the mark in.{ui.RESET}", ui.YELLOW)
            continue
        info_file.set_ignored(item["folder"], not item["ignored"])
        state = "shown again at startup" if item["ignored"] else "ignored: no longer shown at startup"
        ui.bullet(f"{item['title']}: {state}", ui.GREEN)
    ui.blank()


def pick_unfinished(argument: str) -> list:
    """
    @brief Selects unfinished downloads from a /resume, /ignore or /discard argument.
    @param argument Empty for all, or a number from the list.
    @return The selected items (an error is printed when the number is wrong).
    """
    items = info_file.unfinished(OUT)
    if not argument:
        return items
    if argument.isdigit() and 1 <= int(argument) <= len(items):
        return [items[int(argument) - 1]]
    ui.bullet(f"{ui.RED}No unfinished download number {argument}. Type /resume alone to see the list.{ui.RESET}", ui.RED)
    ui.blank()
    return []


def resume(argument: str) -> None:
    """@brief /resume [n]: continues unfinished downloads from their .info file (alone: all but the ignored ones)."""
    items = pick_unfinished(argument)
    if not argument:
        items = [item for item in items if not item["ignored"]]
        if not items:
            show_unfinished()
            return
    for item in items:
        if not item["page_url"]:
            ui.bullet(f"{ui.YELLOW}{item['title']}: no .info file, paste the series link to resume it.{ui.RESET}",
                      ui.YELLOW)
            ui.blank()
            continue
        ui.write(f"{ui.GREY}> {item['title']}{ui.RESET}\n\n")
        process(item["page_url"])


def discard(argument: str) -> None:
    """@brief /discard [n]: deletes the episodes of unfinished downloads, after confirmation."""
    items = pick_unfinished(argument)
    if not items:
        if not argument:
            show_unfinished()
        return
    names = ", ".join(item["title"] for item in items)
    ui.write(f"{ui.YELLOW}Delete the downloaded episodes of {names}? [y/N] {ui.RESET}")
    if input().strip().lower() not in ("y", "yes", "o", "oui"):
        ui.bullet(f"{ui.GREY}Nothing deleted.{ui.RESET}")
        ui.blank()
        return
    for item in items:
        shutil.rmtree(item["folder"], ignore_errors=True)
        ui.bullet(f"Deleted {item['title']}", ui.GREEN)
    try:
        TEMP.rmdir()  # Only succeeds when .temp is empty.
    except OSError:
        pass
    ui.blank()


def show_report_hint(info: Path) -> None:
    """
    @brief Invites the user to report a failure, with the .info file that describes it.
    @param info Resume file of the series (it holds the errors).
    """
    ui.detail(f"{ui.GREY}If this keeps failing, please open an issue at{ui.RESET} "
              f"{ui.ACCENT_LIGHT}{ISSUES_URL}{ui.RESET} {ui.GREY}with the .info file located at:{ui.RESET} "
              f"{ui.TEXT}{shown_path(info)}{ui.RESET}")


def show_help() -> None:
    """@brief Lists what can be typed at the prompt."""
    ui.bullet(f"{ui.BOLD}What you can type{ui.RESET}")
    ui.detail(f"{ui.ACCENT_LIGHT}https://edge.narto-drama.com/detail/watch/<series>/<ep>{ui.RESET}  a Narto Drama link")
    ui.detail(f"{ui.ACCENT_LIGHT}https://v2.dramafren.org/?msdb_book=<ID>&msdb_lang=en{ui.RESET}  a DramaFren link")
    ui.detail(f"{ui.ACCENT_LIGHT}https://<provider>.dramafren.org/...&id=<ID>...{ui.RESET}  an older DramaFren link")
    ui.detail(f"{ui.ACCENT_LIGHT}https://suikora.com/<lang>/drama/<series>[/<ep>]{ui.RESET}  a Suikora link")
    ui.detail(f"{ui.ACCENT_LIGHT}/resume [n]{ui.RESET}  continue unfinished downloads   "
              f"{ui.ACCENT_LIGHT}/ignore [n]{ui.RESET}  hide one at startup   "
              f"{ui.ACCENT_LIGHT}/discard [n]{ui.RESET}  delete them")
    ui.detail(f"{ui.ACCENT_LIGHT}/out{ui.RESET}  open the output folder   {ui.ACCENT_LIGHT}/exit{ui.RESET}  quit")
    ui.blank()


def open_out() -> None:
    """@brief Opens the output folder in the file explorer."""
    OUT.mkdir(exist_ok=True)
    if os.name == "nt":
        os.startfile(OUT)
    else:
        subprocess.Popen(["xdg-open", str(OUT)])
    ui.bullet(f"Opened {OUT}")
    ui.blank()


def run_with_spinner(verb: str, function, *args):
    """
    @brief Runs a function in the background while a spinner turns.
    @return The function's result (its exception is raised again here).
    """
    result, error = [], []
    worker = threading.Thread(target=lambda: _capture(function, args, result, error), daemon=True)
    started = time.monotonic()
    live = ui.Live(lambda f: [ui.spinner_line(f, verb, time.monotonic() - started)])
    with live:
        worker.start()
        while worker.is_alive():
            worker.join(0.1)
    if error:
        raise error[0]
    return result[0]


def _capture(function, args, result, error) -> None:
    """@brief Thread body for run_with_spinner."""
    try:
        result.append(function(*args))
    except Exception as exc:  # noqa: BLE001 - reported to the main thread.
        error.append(exc)


def download(series: narto.Series, folder: Path) -> bool:
    """
    @brief Downloads all episodes with a live progress bar.
    @return True when every episode is on disk.
    """
    progress = dl.Progress(len(series.episodes))
    stop = threading.Event()
    worker = threading.Thread(target=dl.download_all, daemon=True,
                              args=(series, folder, progress, stop, OPTIONS.workers, OPTIONS.retries))
    started = time.monotonic()

    def render(frame):
        elapsed = time.monotonic() - started
        fraction = progress.fraction()
        start_fraction = progress.skipped / progress.total
        size = progress.downloaded_bytes()
        failed = len(progress.failed)
        stats = f"{progress.done}/{progress.total} episodes"
        if failed:
            stats += f" · {failed} failed"
        if size:
            stats += f" · {ui.format_size(size)} · {ui.format_size(size / max(elapsed, 0.1))}/s"
        if progress.status:
            stats += f" · {progress.status}"
        elif not failed and fraction > start_fraction + 0.02 and fraction < 1:  # Retries make the time unpredictable.
            remaining = elapsed * (1 - fraction) / (fraction - start_fraction)
            stats += f" · ~{ui.format_time(remaining)} left"
        bar_width = max(10, min(40, ui.columns() - 60))
        return [
            ui.spinner_line(frame, "Downloading", elapsed),
            f"  {ui.GREY}⎿{ui.RESET}  {ui.bar(fraction, bar_width)} {ui.TEXT}{fraction * 100:3.0f}%{ui.RESET}  {ui.GREY}{stats}{ui.RESET}",
        ]

    live = ui.Live(render)
    try:
        with live:
            worker.start()
            while worker.is_alive():
                worker.join(0.2)
    except KeyboardInterrupt:
        stop.set()
        worker.join()
        live.stop()
        ui.bullet(f"{ui.YELLOW}Download stopped.{ui.RESET} {progress.done}/{progress.total} episodes kept.", ui.YELLOW)
        ui.detail(f"{ui.GREY}/resume (or the same link) continues it later.{ui.RESET}")
        ui.blank()
        return False

    elapsed = time.monotonic() - started
    fetched = progress.done - progress.skipped
    if progress.failed:
        ui.bullet(f"Downloaded {progress.done}/{progress.total} episodes", ui.RED)
        ui.detail(f"{ui.RED}Failed: episode {format_ranges(progress.failed)}{ui.RESET}")
        if progress.errors:
            first = min(progress.errors)
            ui.detail(f"{ui.GREY}ffmpeg (episode {first}): {progress.errors[first][-1]}{ui.RESET}")
        show_report_hint(folder / info_file.INFO_FILE)
        ui.detail(f"{ui.GREY}{progress.done} episodes kept · /resume (or the same link) retries the others{ui.RESET}")
        ui.blank()
        return False
    ui.bullet(f"Downloaded {progress.total} episodes", ui.GREEN)
    if fetched:
        ui.detail(f"{ui.GREY}{fetched} new · {ui.format_size(progress.downloaded_bytes())} in {ui.format_time(elapsed)}{ui.RESET}")
    else:
        ui.detail(f"{ui.GREY}all episodes were already on disk{ui.RESET}")
    return True


## Writes episode numbers compactly, such as 1-3, 7, 9-12.
format_ranges = narto.format_ranges


def merge(series: narto.Series, folder: Path, output: Path) -> bool:
    """
    @brief Merges the episodes with a live progress bar.
    @return True on success.
    """
    state = {"fraction": 0.0, "mode": "copy"}
    result, errors = [], []
    worker = threading.Thread(
        target=lambda: result.append(mg.merge(folder, output,
                                              on_progress=lambda f: state.update(fraction=f),
                                              on_mode=lambda m: state.update(mode=m),
                                              force_reencode=OPTIONS.reencode, errors=errors)),
        daemon=True)
    started = time.monotonic()

    def render(frame):
        verb = "Merging" if state["mode"] == "copy" else "Re-encoding"
        bar_width = max(10, min(40, ui.columns() - 60))
        return [
            ui.spinner_line(frame, verb, time.monotonic() - started),
            f"  {ui.GREY}⎿{ui.RESET}  {ui.bar(state['fraction'], bar_width)} {ui.TEXT}{state['fraction'] * 100:3.0f}%{ui.RESET}"
            f"  {ui.GREY}{len(series.episodes)} episodes → {output.name}{ui.RESET}",
        ]

    with ui.Live(render):
        worker.start()
        while worker.is_alive():
            worker.join(0.2)

    if not (result and result[0]):
        ui.bullet("Merge failed", ui.RED)
        ui.detail(f"{ui.GREY}The episodes are kept in {folder} · /resume tries again{ui.RESET}")
        show_report_hint(info_file.record_error(folder, series, "Merge failed", errors))
        ui.blank()
        return False
    size = output.stat().st_size
    duration = mg.media_duration(output)
    ui.bullet(f"Saved {ui.BOLD}out\\{output.name}{ui.RESET}", ui.GREEN)
    ui.detail(f"{ui.GREY}{ui.format_size(size)} · {ui.format_time(duration)} · episodes deleted{ui.RESET}")
    ui.blank()
    return True


def process(text: str) -> None:
    """@brief Handles one link from start to finish."""
    try:
        series = run_with_spinner("Looking up the series", lambda: sites.load_series(*sites.resolve(text)))
    except narto.SeriesError as exc:
        ui.bullet(f"{ui.RED}{exc}{ui.RESET}", ui.RED)
        ui.blank()
        return
    except OSError as exc:
        ui.bullet(f"{ui.RED}Network error: {exc}{ui.RESET}", ui.RED)
        ui.blank()
        return
    if series.missing and series.refresh:
        # Links the page left empty are asked for one by one, as the site's player does.
        try:
            run_with_spinner(f"Asking the site for {len(series.missing)} missing episode links",
                             narto.fetch_missing, series)
        except narto.SeriesError as exc:
            ui.bullet(f"{ui.RED}{series.title}: {exc}{ui.RESET}", ui.RED)
            ui.blank()
            return

    ui.bullet(f"{ui.BOLD}{series.title}{ui.RESET}", ui.ACCENT)
    count = len(series.episodes)
    counted = (f"{count} episode{'s' if count != 1 else ''}" if series.complete
               else f"{count}/{series.total} episodes available")
    ui.detail(f"{ui.TEXT}{counted}{ui.RESET}"
              f"{ui.GREY}  ·  {series.provider_name}{ui.RESET} {tested_tag(series.provider, series.site)}"
              f"{ui.GREY}{f'  ·  ID {series.book_id}' if series.book_id else ''}{ui.RESET}")
    for warning in (providers.warning(series.provider, series.site), narto.missing_warning(series)):
        if warning:
            ui.detail(f"{ui.YELLOW}⚠ {warning}{ui.RESET}")
    ui.blank()

    output = OUT / f"{series.folder_name}.mp4"
    if output.exists():
        ui.bullet(f"{ui.YELLOW}Already merged{ui.RESET}", ui.YELLOW)
        ui.detail(f"{ui.GREY}out\\{output.name} — delete it to download the series again{ui.RESET}")
        ui.blank()
        return

    folder = TEMP / series.folder_name
    # Check one link that still has to be downloaded, so a provider whose links
    # are refused is reported at once instead of failing episode after episode.
    missing = [e for e in series.episodes if not info_file.episode_path(folder, e.number).exists()]
    # With episodes already on disk the provider works: a few dead links are left to the
    # download, which retries them after the site's cooldown, instead of stopping here.
    if missing and len(missing) == len(series.episodes):
        try:
            run_with_spinner("Checking the stream links", narto.check_access, series, missing)
        except narto.SeriesError as exc:
            ui.bullet(f"{ui.RED}{exc}{ui.RESET}", ui.RED)
            show_report_hint(info_file.record_error(folder, series, "Stream links refused",
                                                    [str(exc), f"URL: {missing[0].url}"]))
            ui.blank()
            return
        except OSError as exc:
            ui.bullet(f"{ui.RED}Network error: {exc}{ui.RESET}", ui.RED)
            ui.blank()
            return

    if not download(series, folder):
        return
    if series.complete:
        merge(series, folder, output)
    elif ask_partial_merge(series, folder):
        available = format_ranges(e.number for e in series.episodes)
        merge(series, folder, OUT / f"{series.folder_name} (episodes {available}).mp4")


def ask_partial_merge(series: narto.Series, folder: Path) -> bool:
    """
    @brief For a series with missing episodes, asks whether to merge the available ones anyway.

    A partial merge is named "<Series> (episodes 1-12).mp4", so the series is
    not taken as already merged later. Without a prompt (series given on the
    command line), nothing is merged and the episodes stay in out/.temp.
    @return True to merge.
    """
    count = len(series.episodes)
    answer = "n"
    if not OPTIONS.targets:
        ui.write(f"{ui.ACCENT}?{ui.RESET} Merge the {count} available episodes anyway? {ui.GREY}[y/N]{ui.RESET} ")
        try:
            answer = input().strip().lower()
        except (KeyboardInterrupt, EOFError):
            answer = "n"
        ui.blank()
    if answer in ("y", "yes", "o", "oui"):
        return True
    ui.bullet(f"{ui.YELLOW}Not merged: {count} of {series.total} episodes.{ui.RESET}", ui.YELLOW)
    ui.detail(f"{ui.GREY}Episodes kept in {shown_path(folder)} · paste the link again later in case "
              f"the site adds the others{ui.RESET}")
    ui.blank()
    return False


def main(argv=None) -> None:
    """@brief Processes the series given on the command line, or runs the prompt loop."""
    global OUT, TEMP, OPTIONS
    OPTIONS = parse_args(argv)
    OUT = (OPTIONS.out or ROOT / "out").resolve()
    TEMP = OUT / ".temp"

    ui.setup(APP_NAME)
    welcome()
    if not ffmpeg.available():
        ui.bullet(f"{ui.RED}ffmpeg was not found{ui.RESET}", ui.RED)
        ui.detail(f"{ui.GREY}Install it with {ui.TEXT}winget install Gyan.FFmpeg{ui.GREY}, then open this window again.{ui.RESET}")
        ui.blank()
        if not OPTIONS.targets:
            input(f"{ui.GREY}Press Enter to close…{ui.RESET}")
        sys.exit(1)

    if OPTIONS.targets:
        for target in OPTIONS.targets:
            ui.write(f"{ui.GREY}> {target}{ui.RESET}\n\n")
            process(target)
        return

    while True:
        try:
            text = ui.prompt(HINT)
        except (KeyboardInterrupt, EOFError):
            break
        command = text.lower()
        if not text:
            continue
        if command in ("/exit", "/quit", "exit", "quit", "/q"):
            break
        if command in ("/help", "?", "help"):
            show_help()
        elif command == "/out":
            open_out()
        elif command.split()[0] in ("/resume", "/discard", "/ignore"):
            name, _, argument = command.partition(" ")
            try:
                {"/resume": resume, "/discard": discard, "/ignore": ignore}[name](argument.strip())
            except KeyboardInterrupt:
                ui.write(ui.ESC + "?25h")
                ui.bullet(f"{ui.YELLOW}Stopped.{ui.RESET}", ui.YELLOW)
                ui.blank()
        else:
            try:
                process(text)
            except KeyboardInterrupt:
                ui.write(ui.ESC + "?25h")
                ui.bullet(f"{ui.YELLOW}Stopped.{ui.RESET}", ui.YELLOW)
                ui.blank()
    ui.write(f"\n{ui.GREY}Bye!{ui.RESET}\n")


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 - keep the window open to show the error.
        ui.write(ui.ESC + "?25h" + ui.RED)
        traceback.print_exc()
        ui.write(ui.RESET)
        input("Press Enter to close…")
