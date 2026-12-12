"""
@file ffmpeg.py
@brief ffmpeg helpers: input options for the site's streams and child process handling.

Standalone use (see --help):
    python -m src.media.ffmpeg     check that ffmpeg and ffprobe are installed
"""

import argparse
import os
import shutil
import subprocess
import sys
import threading

from ..providers.narto.series import USER_AGENT

## Options for every stream URL.
INPUT_OPTIONS = [
    "-protocol_whitelist", "file,http,https,tcp,tls,crypto,data,httpproxy",
    "-user_agent", USER_AGENT,
]
## Extra options for HLS playlists only (ffmpeg rejects them for a plain MP4 URL):
## the proxy serves segments without a .ts extension and the key as a data: URI.
HLS_INPUT_OPTIONS = [
    "-extension_picky", "0",
    "-allowed_extensions", "ALL",
]


def input_options(playlist: bool) -> list:
    """
    @brief ffmpeg options to put before -i for an episode stream.
    @param playlist True for an HLS playlist, False for a plain video file.
    """
    return INPUT_OPTIONS + (HLS_INPUT_OPTIONS if playlist else [])


def media_duration(source) -> float:
    """
    @brief Duration of a media file or URL in seconds (0 when ffprobe cannot read it).
    @param source Local path or stream URL.
    """
    options = ["-user_agent", USER_AGENT] if str(source).startswith("http") else []
    result = subprocess.run(["ffprobe", "-v", "error", *options, "-show_entries", "format=duration",
                             "-of", "default=nw=1:nk=1", str(source)], capture_output=True, text=True, timeout=60)
    try:
        return float(result.stdout.strip())
    except ValueError:
        return 0.0

## Windows job object that owns every ffmpeg process started here (see kill_with_parent).
_JOB = None
_JOB_LOCK = threading.Lock()


def available() -> bool:
    """@brief True when both ffmpeg and ffprobe are on the PATH."""
    return bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def kill_with_parent(process: subprocess.Popen) -> None:
    """
    @brief Makes a child process end when this Python process ends, even if it is killed.

    On Windows, children survive their parent. A surviving ffmpeg would keep
    writing an episode while a resumed run downloads the same one. Every child
    is put in a job object flagged KILL_ON_JOB_CLOSE: when Python exits for
    any reason, Windows closes the job and stops the children. Elsewhere this
    does nothing.
    @param process Child process to attach.
    """
    global _JOB
    if os.name != "nt":
        return
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.windll.kernel32
    with _JOB_LOCK:
        if _JOB is None:
            class BasicLimits(ctypes.Structure):
                _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                            ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                            ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                            ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                            ("SchedulingClass", wintypes.DWORD)]

            class IoCounters(ctypes.Structure):
                _fields_ = [(name, ctypes.c_uint64) for name in (
                    "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                    "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

            class ExtendedLimits(ctypes.Structure):
                _fields_ = [("BasicLimitInformation", BasicLimits), ("IoInfo", IoCounters),
                            ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                            ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

            kernel.CreateJobObjectW.restype = wintypes.HANDLE
            kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
            kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
            kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
            job = kernel.CreateJobObjectW(None, None)
            limits = ExtendedLimits()
            limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            # 9 = JobObjectExtendedLimitInformation
            kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
            _JOB = job
        kernel.AssignProcessToJobObject(_JOB, wintypes.HANDLE(int(process._handle)))


def parse_args(argv=None) -> argparse.Namespace:
    """@brief Command-line options."""
    parser = argparse.ArgumentParser(description="Check that ffmpeg and ffprobe are installed.")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    """@brief Command-line entry point: prints where ffmpeg and ffprobe are, and their version."""
    parse_args(argv)
    ok = True
    for tool in ("ffmpeg", "ffprobe"):
        path = shutil.which(tool)
        if not path:
            print(f"{tool}: not found (Windows: winget install Gyan.FFmpeg)")
            ok = False
            continue
        version = subprocess.run([tool, "-version"], capture_output=True, text=True).stdout.split("\n")[0]
        print(f"{tool}: {path}\n    {version}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
