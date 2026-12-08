# CLAUDE.md (Solaxor)

Notes for working on this repository. User-facing documentation is in README.md.

## Conventions
- Python 3.10+, standard library only; ffmpeg/ffprobe must be on PATH.
- Code, comments, commits and docs in English. Doxygen-style docstrings (`@file`, `@brief`, `@param`, `@return`).
- Every module has an argparse `main()` and runs on its own from the project folder: `python -m src.<package>.<module> --help` (not `python src/...py`: modules use relative imports).
- `src/__init__.py` defines `ROOT` and `DEFAULT_OUT`; modules take the default output folder from there.
- One commit per change; never push without the maintainer's confirmation.
- On Windows the Bash tool collapses `\\` to `\`: edit files containing backslashes with Write/Edit, not shell heredocs.

## Layout
- `run.py`: interactive terminal UI (double-click on Windows opens it in a console). With targets on the command line it processes them and exits.
- `src/narto/`: the site. `series.py` (`Series`, `Episode`, `resolve`, `load_series`, `check_access`, `http_get`), `providers.py` + `providers.json`.
- `src/media/`: ffmpeg work. `download.py` (`Progress`, `download_all`), `resume.py` (`.info`: `write_info`, `record_error`, `set_ignored`, `episode_path`, `unfinished`), `merge.py` (concat demuxer, stream copy then re-encode fallback, deletes episodes on success), `ffmpeg.py` (`input_options`, `media_duration`, `kill_with_parent`, `available`).
- `src/ui/terminal.py`: ANSI toolkit (boxes, prompt, spinner `|/-\`, progress bar, Live redraw). `python -m src.ui.terminal --prompt` previews it.
- Dependencies point one way: `narto` <- `media` <- `run.py`; `ui` depends on nothing else.
- Output (git-ignored): `out/<Series>.mp4`, episodes in `out/.temp/<Series>/ep_NNN.mp4` (`ep_NNN.<pid>.part.mp4` while downloading). "Already merged" = `out/<Series>.mp4` exists.

## Site facts (Narto Drama)
- Watch page: `https://edge.narto-drama.com/detail/watch/<slug>/<ep>?lang=en-US`, plain HTTP, no Cloudflare. The `/<ep>` part is required for the episode list. `nartodrama.com` (no `edge.`) serves a JS cookie check.
- DramaFren (`goodshort.dramafren.org`) is behind Cloudflare; only its `id=` is used.
- Series ID to slug: `GET /search?q=<id>&limit=10&lang=en-US` with `X-Requested-With: XMLHttpRequest` returns JSON `items` with `url` and `_score`.
- The page embeds `const episodeItemsRaw = [...]` (`number`, `play_url`, ...) and `const movieSourceAppName = "<provider>"`.
- GoodShort `play_url`: `https://stream-e1.nartodrama-api.online/e/m/<base64 JSON>.<sig>?mh=1`; payload has `src`, `book` (series ID), `exp` (~1 day), `gsk` (AES key). The proxy playlist gives the key as a `data:` URI and segments as `/e/s/<token>` without extension, hence `data` in the protocol whitelist and `HLS_INPUT_OPTIONS` (`-extension_picky 0 -allowed_extensions ALL`) in `src/media/ffmpeg.py`.
- NetShort `play_url`: `https://video.netshort.com/...?auth_key=<expiry>-...&mime_type=video_mp4`, a plain MP4 file, not HLS. ffmpeg rejects the HLS-only options for it ("Option allowed_extensions not found"), so `download.py` checks each stream with `is_playlist` (first bytes start with `#EXTM3U`) and passes `input_options(playlist)`; progress uses `media_duration` (ffprobe) instead of the playlist durations. Only the first (free) episodes have a `play_url` (12 of 58 in the series tested); the others are listed with `play_url: ""`, and `refresh-source` answers `ok` with an empty link, then 429 `refresh_source_recently_failed`; the site's player cannot play them either. `check_access` and `playlist_duration` only read the first bytes, never a whole video.
- ShortPeak `play_url`: `https://api.nartodrama-api.online/sp-cdn/t/1.shortpeak.<uuid>.<expiry>.<sig>/hls/.../master.m3u8`, cached server-side, expires within hours; stale ones return 403. The player renews them through `https://nartodrama.com/e/rs/detail/watch/<slug>/<ep>/refresh-source?lang=en-US&rs_ctx=<refreshSourceContextToken>` (JSON: `play_url`, `subtitle_url`, `multi_subtitles`). Tested 2026-12: it returned the same expired links even with `no_cache=1`, and the site's own player failed too. Subtitles are separate VTT files.
- Vidio streams are DRM-protected.
- `src/narto/providers.json`: site name (`movieSourceAppName`, lower case) -> `name`, `status` (`supported` | `limited` | `failing` | `drm` | `untested`; `limited` also takes a `limit` text such as "free episodes only", shown in the tag), `tested` (date of the last try), optional `note`. Read by `info` / `warning` / `label` in `src/narto/providers.py`; unknown providers default to `untested`. The CLI shows `[✓ tested <date>]`, `[✗ failed <date>]`, `[DRM]` or `[untested]`, plus a warning for anything not supported. After testing a provider, update its entry and its badge in the README.md provider table (shields.io, `--` for `-` in dates).

## Behaviour worth knowing
- `check_access` probes the first missing episode before downloading, so refused providers fail early (recorded in `.info`). No retry on HTTP 403.
- Missing episodes: `load_series` keeps listed episodes without a `play_url` in `Series.missing` (`total`, `complete`, `missing_warning`). `run.py` shows `N/total episodes available`, downloads what exists and asks before merging into `<Series> (episodes 1-12).mp4` (never under the full name, so "already merged" stays correct); with command-line targets it never merges a partial series. `.info` records `total` (all listed episodes) and `missing`.
- Resume: `.info` JSON in each episode folder (`read_info`/`write_info`/`unfinished`), written atomically after each episode; size mismatch triggers a re-download. `run.py` offers to resume at startup (`[Y/n/i]`; `i` sets `"ignored": true` in the `.info` via `set_ignored`, so later sessions list it as ignored without asking; any later `write_info` drops the flag), plus `/resume [n]` and `/discard [n]`.
- Resume: `.info` JSON in each episode folder (`read_info`/`write_info`/`unfinished`), written atomically after each episode; size mismatch triggers a re-download. `run.py` lists them at startup (no question) and has `/resume [n]`, `/ignore [n]` and `/discard [n]`. `/ignore n` toggles `"ignored": true` in the `.info` (`set_ignored`): ignored downloads are only counted in the startup notice and skipped by `/resume` alone; any later `write_info` drops the flag.
- Orphan ffmpeg processes: on Windows children survive their parent, and a leftover ffmpeg once corrupted a resumed episode. Every ffmpeg is put in a KILL_ON_JOB_CLOSE job object (`kill_with_parent`), `.part` names include the PID, and stale `.part` files are deleted before a run.
- Repository: https://github.com/emnq/Solaxor. No log files: errors go into the series' `.info` (`failed` per episode, `last_error` via `record_error` for refused links and failed merges). `ISSUES_URL`, `shown_path` and `report_hint` in `src/__init__.py` build the "please open an issue ... with the .info file located at: <path>" message (`run.py` `show_report_hint`, and the standalone modules); providers that are not `supported` get a warning under the series header.
- Merge writes `<Series>.merging.mp4` and renames it only on success.
