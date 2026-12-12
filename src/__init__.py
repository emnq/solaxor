"""
@file __init__.py
@brief Solaxor source package, used by run.py.

- providers: the sites, one folder each, and the provider list (providers.json):
  - narto: the Narto Drama site (series lookup); also reached through older DramaFren links.
  - dramafren: the DramaFren v2 site.
  - suikora: the Suikora site (series lookup).
- sites: picks the right site reader for a link.
- media: ffmpeg work (episode downloads, resume file, merge).
- ui: terminal toolkit.

Every module also runs on its own from the project folder, for example
    python -m src.media.download --help
"""

from pathlib import Path

## Project folder (the one holding run.py).
ROOT = Path(__file__).resolve().parent.parent
## Default output folder.
DEFAULT_OUT = ROOT / "out"
## Where users report problems.
ISSUES_URL = "https://github.com/emnq/solaxor/issues"


def shown_path(path: Path) -> str:
    """@brief A path as shown to the user: relative to the project folder when inside it, else absolute."""
    path = Path(path).resolve()
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def report_hint(info_path: Path) -> str:
    """
    @brief Message inviting the user to report a failure.
    @param info_path The .info file that holds the details of the failure.
    """
    return (f"If this keeps failing, please open an issue at {ISSUES_URL} "
            f"with the .info file located at: {shown_path(info_path)}")
