"""
@file terminal.py
@brief Small terminal toolkit: colors, boxes, prompt, live spinner and progress bar.

Only the standard library is used, so run.py works with a double-click on any
Python install. ANSI escape codes are enabled on the Windows console at startup.

Standalone use (see --help):
    python -m src.ui.terminal [--seconds N] [--prompt]
"""

import os
import re
import shutil
import sys
import threading

ESC = "\x1b["
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def rgb(r: int, g: int, b: int) -> str:
    """@brief 24-bit foreground color code."""
    return f"{ESC}38;2;{r};{g};{b}m"


RESET = ESC + "0m"
BOLD = ESC + "1m"
ITALIC = ESC + "3m"
ACCENT = rgb(87, 137, 217)
ACCENT_LIGHT = rgb(127, 159, 235)
TEXT = rgb(230, 230, 230)
GREY = rgb(140, 140, 140)
DARK = rgb(70, 70, 70)
GREEN = rgb(78, 186, 101)
RED = rgb(255, 107, 128)
YELLOW = rgb(255, 193, 7)

## Rotating bar: | / - \
SPINNER = "|/-\\"
BAR_PARTS = "▏▎▍▌▋▊▉"


def setup(title: str) -> None:
    """
    @brief Prepares the console: UTF-8 output, ANSI codes, window title.
    @param title Window title.
    """
    if os.name == "nt":
        import ctypes
        kernel = ctypes.windll.kernel32
        kernel.SetConsoleOutputCP(65001)
        kernel.SetConsoleCP(65001)
        handle = kernel.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if kernel.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel.SetConsoleMode(handle, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    for stream in (sys.stdout, sys.stdin):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    write(f"\x1b]0;{title}\x07")


def write(text: str) -> None:
    """@brief Writes text and flushes it at once."""
    sys.stdout.write(text)
    sys.stdout.flush()


def columns() -> int:
    """@brief Terminal width."""
    return shutil.get_terminal_size((100, 30)).columns


def visible_len(text: str) -> int:
    """@brief Length of a string once its color codes are removed."""
    return len(ANSI_RE.sub("", text))


def fit(text: str, width: int) -> str:
    """
    @brief Cuts a colored string to a visible width, keeping its color codes.
    @param text String that may contain color codes.
    @param width Maximum visible width.
    """
    if visible_len(text) <= width:
        return text
    out, count = [], 0
    for match in re.finditer(r"(\x1b\[[0-9;?]*[A-Za-z])|(.)", text, re.S):
        if match.group(1):
            out.append(match.group(1))
        elif count < width - 1:
            out.append(match.group(2))
            count += 1
    return "".join(out) + "…" + RESET


def box(lines: list, width: int, color: str = ACCENT) -> None:
    """
    @brief Draws text inside a rounded box.
    @param lines Lines of text (may contain color codes).
    @param width Total box width.
    @param color Border color.
    """
    inner = width - 4
    out = [f"{color}╭{'─' * (width - 2)}╮{RESET}"]
    for line in lines:
        line = fit(line, inner)
        out.append(f"{color}│{RESET} {line}{' ' * (inner - visible_len(line))} {color}│{RESET}")
    out.append(f"{color}╰{'─' * (width - 2)}╯{RESET}")
    write("\n".join(out) + "\n")


def bullet(text: str, color: str = TEXT) -> None:
    """@brief Prints a status line starting with a colored dot."""
    write(f"{color}●{RESET} {text}{RESET}\n")


def detail(text: str) -> None:
    """@brief Prints an indented detail line under a status line."""
    write(f"  {GREY}⎿{RESET}  {text}{RESET}\n")


def blank() -> None:
    """@brief Prints an empty line."""
    write("\n")


def prompt(hint: str) -> str:
    """
    @brief Reads one line inside a full-width rounded input box.
    @param hint Grey help text shown under the box.
    @return What the user typed, stripped.
    """
    width = max(20, columns() - 1)
    # Reserve room first, so the cursor moves below stay valid if the screen scrolls.
    write("\n" * 8 + f"{ESC}8A" + "\x1b7")
    write(f"{GREY}╭{'─' * (width - 2)}╮\n"
          f"│{RESET} {ACCENT}>{RESET} {' ' * (width - 5)}{GREY}│\n"
          f"╰{'─' * (width - 2)}╯{RESET}\n"
          f"  {GREY}{hint}{RESET}")
    # The cursor is on the hint line: go back up to the "> " line, after the marker.
    write(f"{ESC}2A{ESC}5G{TEXT}")
    try:
        answer = input().strip()
    finally:
        # Replace the box with the answer, as a line of the transcript.
        write(RESET + "\x1b8" + ESC + "J")
    if answer:
        write(f"{GREY}> {answer}{RESET}\n\n")
    return answer


def bar(fraction: float, width: int) -> str:
    """
    @brief Draws a smooth progress bar.
    @param fraction Progress from 0 to 1.
    @param width Bar width in characters.
    """
    fraction = min(max(fraction, 0.0), 1.0)
    eighths = int(fraction * width * 8)
    filled = "█" * (eighths // 8) + (BAR_PARTS[eighths % 8 - 1] if eighths % 8 else "")
    return f"{ACCENT}{filled}{DARK}{'━' * (width - len(filled))}{RESET}"


def format_size(size: float) -> str:
    """@brief Human-readable size."""
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit in ("B", "KB") else f"{size:.1f} {unit}"
        size /= 1024
    return ""


def format_time(seconds: float) -> str:
    """@brief Human-readable duration, such as 1h 14m or 2m 05s."""
    seconds = int(seconds)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}h {minutes:02d}m"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


class Live:
    """
    @brief Redraws a block of lines in place, several times a second.

    Use as a context manager. render(frame) returns the lines to show. While
    the block is live nothing else must be printed.
    """

    def __init__(self, render, interval: float = 0.1):
        self.render = render
        self.interval = interval
        self._stop = threading.Event()
        self._thread = None
        self._height = 0
        self._frame = 0

    def __enter__(self):
        write(ESC + "?25l")
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self.stop()
        return False

    def _run(self):
        while not self._stop.is_set():
            self._draw(self.render(self._frame))
            self._frame += 1
            self._stop.wait(self.interval)

    def _draw(self, lines):
        width = columns() - 1
        out = f"{ESC}{self._height}A" if self._height else ""
        out += "\r" + "".join(f"{ESC}2K{fit(line, width)}{RESET}\n" for line in lines) + ESC + "J"
        self._height = len(lines)
        write(out)

    def stop(self, final_lines=()):
        """
        @brief Stops redrawing and replaces the block with final lines.
        @param final_lines Lines left on screen (the block is cleared if empty).
        """
        if self._thread is None:
            return
        self._stop.set()
        self._thread.join()
        self._thread = None
        self._draw(list(final_lines))
        write(ESC + "?25h")


def spinner_line(frame: int, verb: str, elapsed: float, hint: str = "ctrl+c to stop") -> str:
    """
    @brief Spinner status line in the style of an agent CLI.
    @param frame Animation frame number.
    @param verb Action shown next to the spinner.
    @param elapsed Seconds since the action started.
    @param hint Grey hint shown after the time.
    """
    glyph = SPINNER[frame % len(SPINNER)]
    return f"{ACCENT}{glyph}{RESET} {ACCENT_LIGHT}{verb}…{RESET} {GREY}({format_time(elapsed)} · {hint}){RESET}"


def demo(seconds: float, with_prompt: bool) -> None:
    """
    @brief Shows every element of the toolkit, to check how the terminal renders them.
    @param seconds Length of the fake progress bar.
    @param with_prompt Also show the input box.
    """
    import time
    setup("ui demo")
    box([f"{ACCENT}✻{RESET} {BOLD}terminal.py demo{RESET}", "", f"  {GREY}{ITALIC}colors, box, bullets, live bar{RESET}"],
        min(64, columns() - 1))
    blank()
    bullet(f"{BOLD}Some series title{RESET}", ACCENT)
    detail(f"{TEXT}55 episodes{RESET}{GREY}  ·  ID 12345678901{RESET}")
    blank()
    started = time.monotonic()

    def render(frame):
        fraction = min((time.monotonic() - started) / seconds, 1.0)
        return [spinner_line(frame, "Downloading", time.monotonic() - started),
                f"  {GREY}⎿{RESET}  {bar(fraction, 40)} {TEXT}{fraction * 100:3.0f}%{RESET}  {GREY}demo{RESET}"]

    live = Live(render)
    with live:
        time.sleep(seconds)
        live.stop([f"{GREEN}●{RESET} Done", f"  {GREY}⎿{RESET}  {GREY}{format_size(280367283)} · {format_time(4446)}{RESET}"])
    if with_prompt:
        answer = prompt("Type anything and press Enter")
        bullet(f"You typed: {answer}", GREEN)


def main(argv=None) -> int:
    """@brief Command-line entry point: preview the interface."""
    import argparse
    parser = argparse.ArgumentParser(description="Preview the terminal interface used by run.py.")
    parser.add_argument("--seconds", type=float, default=3.0, help="length of the fake progress bar")
    parser.add_argument("--prompt", action="store_true", help="also show the input box")
    args = parser.parse_args(argv)
    demo(args.seconds, args.prompt)
    return 0


if __name__ == "__main__":
    sys.exit(main())
