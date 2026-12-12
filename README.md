# Solaxor

Downloads every episode of a short-drama series and merges them, in order, into
a single MP4 file.

## Installation

1. Install Python 3.10 or newer (standard library only, nothing to `pip install`).
2. Install ffmpeg and make sure `ffmpeg` and `ffprobe` are on the PATH
   (Windows: `winget install Gyan.FFmpeg`; macOS: `brew install ffmpeg`;
   Linux: your package manager).
3. Clone the repository:

```
git clone https://github.com/emnq/Solaxor.git
cd Solaxor
```

## Usage

Double-click `run.py`. A terminal opens; paste a DramaFren, Narto Drama or
Suikora URL:

- DramaFren series or episode URL: `https://v2.dramafren.org/?msdb_book=<ID>&msdb_lang=en`
- Older DramaFren episode URL: `https://<provider>.dramafren.org/index.php?page=watch&id=<ID>&ep=<N>&lang=en`
- Narto Drama episode URL: `https://edge.narto-drama.com/detail/watch/<series>/<episode>?lang=en-US`
- Narto Drama import link (provider explorer): `https://edge.narto-drama.com/search/import?provider=<provider>&book_id=<ID>&...`
- Suikora series or episode URL: `https://suikora.com/en/drama/<series>` or `https://suikora.com/en/drama/<series>/<episode>`

The title, the provider and the number of episodes are shown, the episodes are
downloaded with a progress bar into `out/.temp/<Series>/`, then merged into
`out/<Series>.mp4` and deleted. A series already in `out/` is skipped, and an
interrupted download resumes where it stopped.

Prompt commands: `/help`, `/out` (open the output folder), `/resume [n]`,
`/ignore [n]`, `/discard [n]`, `/exit`.

### Resume and errors

- Each episode folder holds a `.info` file (JSON): the series page, provider,
  episode count, and for every episode on disk its file, size and download
  time. It is updated after each episode.
- The same file records what went wrong: the stream link and ffmpeg errors of
  each failed episode (`failed`), and the last problem that is not tied to
  one episode, such as refused links or a failed merge (`last_error`).
- When `run.py` opens, unfinished downloads are listed. `/resume` resumes them
  all and `/resume 2` only the second one; `/discard [n]` deletes their
  episodes after a confirmation.
- `/ignore 2` hides the second one from that list (the mark is kept in its
  `.info`; `/ignore 2` again shows it, `/ignore` alone lists all). An ignored download is only counted at
  startup and skipped by `/resume` alone, but `/resume 2` still continues it,
  and downloading it again clears the mark.
- When the page leaves some stream links empty, the tool first asks the site
  for them one by one, as its player does when an episode is opened (this
  fills ShortMax series, whose page only has links for episodes played
  recently). It stops after 3 episodes in a row without a link.
- Some series still lack episodes after that (providers that keep later
  episodes locked in their app, such as NetShort). The header
  then shows, for example, `12/58 episodes available` with a warning; the
  available episodes are downloaded, and the tool asks before merging them
  into `<Series> (episodes 1-12).mp4`. Otherwise they stay in `out/.temp`,
  in case the site adds the others later.
- On resume, episodes already on disk are kept; one whose size differs from the
  size recorded in `.info` is downloaded again.
- ffmpeg processes are tied to the Python process: if the window is closed or
  the program is killed, they stop too, so a later resume never collides with
  a leftover download.

Command line, from the project folder (every command has `--help`):

```
python run.py [URL ...] [--out DIR] [--workers N] [--retries N] [--reencode]
python -m src.narto.series URL [--check] [--episodes]   show a Narto Drama / DramaFren series
python -m src.suikora.series URL [--check] [--episodes]  show a Suikora series
python -m src.dramafren.series URL [--check] [--episodes]  show a DramaFren v2 series
python -m src.narto.providers [SITE] [PROVIDER]                site and provider status
python -m src.media.download URL [--info] [--out DIR] [--workers N] [--retries N]
python -m src.media.merge FOLDER OUTPUT.mp4 [--reencode] [--keep]
python -m src.media.resume [--out DIR]                         unfinished downloads
python -m src.media.ffmpeg                                     check ffmpeg
python -m src.ui.terminal [--seconds N] [--prompt]             interface demo
```

## Supported sites

| Site | Link | How it is read |
|---|---|---|
| **Narto Drama** | `https://edge.narto-drama.com/detail/watch/<series>/<ep>` | The watch page lists every episode with a stream link. |
| **DramaFren v2** | `https://v2.dramafren.org/?msdb_book=<ID>&msdb_lang=en` | Read from the site itself: the episode list its player loads, with a plain MP4 link per episode. The best quality offered is taken (1080p; the site's player starts on 720p). |
| **DramaFren** (older links) | `https://<provider>.dramafren.org/index.php?page=watch&id=<ID>&ep=<N>` | Only the series ID is used: the series is read from Narto Drama, so it has Narto Drama's providers. |
| **Suikora** | `https://suikora.com/en/drama/<series>` | The episode page lists every episode; each one is played through the site's own `/s/<hash>` proxy. |

Each site has its own providers (the apps behind its series), listed below. A
provider of the same name on two sites is not necessarily the same one.

## How it works (Narto Drama and older DramaFren links)

The `<provider>.dramafren.org` sites are behind a Cloudflare check that blocks scripts, so the tool
goes through Narto Drama, which lists the same catalogue:

- a DramaFren link only gives the series ID (`id=`); the ID is looked up with
  the Narto Drama search;
- the Narto Drama watch page embeds the episode list with one HLS stream link
  per episode;
- some links on the page have already expired; the tool then asks the site
  for a new one, the same way the site's own player does, and tries again;
- ffmpeg downloads each stream (decrypting it when the stream is AES-128
  encrypted) and merges the episodes without re-encoding.

Suikora: the page of an episode embeds the whole episode list, with a server
and a hash per episode. The tool opens each episode as the site's player does,
through `https://suikora.com/s/<hash>/index.m3u8`; the stream hosts behind it
refuse direct requests (HTTP 403). The site's ad-based unlock of the later
episodes is only a screen of its player: the stream link of every episode is
given the same way.

## Supported providers

The provider of a series is displayed under its title, with a label:

- `[✓ tested <date>]`: verified end to end (a full series downloaded and
  merged) on that date;
- `[✓ limited <date> · free episodes only]`: downloads work, but only part of
  each series is available (for example the free episodes);
- `[✗ failed <date>]`: tried on that date and it failed;
- `[DRM]`: the streams cannot be downloaded;
- `[untested]`: never tried.

Anything but a fully supported provider also shows a warning before the download. Sites change,
so an old date is a hint, not a guarantee. The list, by site, is kept in
[`src/narto/providers.json`](src/narto/providers.json).

Tried an untested provider? Whether it worked or not, an
[issue](https://github.com/emnq/Solaxor/issues) with the provider name and a
series link helps keep this table up to date.

### Narto Drama

| Provider | Status | Last tested | Notes |
|---|---|---|---|
| **GoodShort** | Supported | ![tested 2026-12-06](https://img.shields.io/badge/tested-2026--12--06-brightgreen) | Full 55-episode series downloaded and merged in about one minute. This is the provider behind `goodshort.dramafren.org`. |
| **ReelShort** | Supported | ![tested 2026-12-06](https://img.shields.io/badge/tested-2026--12--06-brightgreen) | A full series downloaded and merged. |
| **StardustTV** | Supported | ![tested 2026-12-06](https://img.shields.io/badge/tested-2026--12--06-brightgreen) | A full series downloaded and merged. |
| **DramaWave** | Supported | ![tested 2026-12-06](https://img.shields.io/badge/tested-2026--12--06-brightgreen) | A full 45-episode series downloaded and merged. |
| **StoryReel** | Supported | ![tested 2026-12-07](https://img.shields.io/badge/tested-2026--12--07-brightgreen) | A full 25-episode series downloaded and merged. |
| **ShortMax** | Supported | ![tested 2026-12-07](https://img.shields.io/badge/tested-2026--12--07-brightgreen) | A full 27-episode series downloaded and merged. The page only has stream links for episodes played recently on the site; the tool asks the site for the others, as its player does. |
| **AnyReel** | Supported | ![tested 2026-12-11](https://img.shields.io/badge/tested-2026--12--11-brightgreen) | A full 59-episode series downloaded and merged in about one minute. |
| **FreeReels** | Supported | ![tested 2026-12-11](https://img.shields.io/badge/tested-2026--12--11-brightgreen) | A full 53-episode series downloaded and merged in about five and a half minutes. |
| **NetShort** | Supported, free episodes only | ![limited 2026-12-07](https://img.shields.io/badge/limited-2026--12--07-yellow) | Only the free episodes download: Narto Drama has no stream link for the later ones (12 of 58 in the series tested) and its own player cannot play them either. NetShort serves plain MP4 files instead of HLS playlists; the tool detects the stream type of each episode. |
| **Moviebox** | Supported, some series may fail | ![limited 2026-12-11](https://img.shields.io/badge/limited-2026--12--11-yellow) | Full series of 50 and 52 episodes downloaded and merged ("DramaBox Exclusive" series on the site are served by Moviebox), but the download of some series fails and some episodes are much slower (a series takes from 3 to 30 minutes or more): `/resume` (or pasting the link again) another time continues where it stopped. The stream links on the page have expired; the tool renews them through the site, and some renewed links are dead until the site's cooldown is over (up to a few minutes), so the tool waits and tries those episodes again at the end; one that still fails is retried on the next `/resume`. |
| **ShortPeak** | Supported, first 3 episodes only | ![limited 2026-12-11](https://img.shields.io/badge/limited-2026--12--11-yellow) | Only episodes 1 to 3 download: Narto Drama marks the later ones as not playable and gives no stream link for them (3 of 40 and 3 of 31 in the two series checked). The videos also have no burned-in subtitles: the English subtitles are a separate `.vtt` file that is not downloaded. |
| **PineDrama** | Supported, last episodes may be missing | ![limited 2026-12-11](https://img.shields.io/badge/limited-2026--12--11-yellow) | The last episodes of a series may not be available: in the one series tested, 46 of 50 episodes downloaded, and the others have no stream link and do not load on the site either. How many are missing may vary from one series to another. |
| **JoyReels** | Not supported | ![failed 2026-12-11](https://img.shields.io/badge/failed-2026--12--11-red) | All the stream links have expired (HTTP 410), and when asked for new ones the site gives expired links again. Same result on the three series tried. |
| Vidio | Not supported | ![DRM](https://img.shields.io/badge/DRM-not%20downloadable-red) | DRM-protected streams (licence server); they cannot be downloaded. |
| DramaBox, DreameShort, MoboReels, Melolo | Unknown | ![untested](https://img.shields.io/badge/untested-lightgrey) | Named in Narto Drama's player code. They may work if their pages give stream links that are still valid; try one series with `python -m src.narto.series <link> --check`, which also checks that the first episode can be read. |

### DramaFren

| Provider | Status | Last tested | Notes |
|---|---|---|---|
| **DramaBox** | Supported | ![tested 2026-12-12](https://img.shields.io/badge/tested-2026--12--12-brightgreen) | The series of `v2.dramafren.org`. A full 51-episode series downloaded and merged in 1080p (453 MB, the download took 39 seconds). |

The older links (`<provider>.dramafren.org`, with `id=`) have the providers of
Narto Drama (see above). They work only if Narto Drama indexes the same ID; only
`goodshort.dramafren.org` has been tested.

### Suikora

| Provider | Status | Last tested | Notes |
|---|---|---|---|
| **Suikora S2** | Supported | ![tested 2026-12-11](https://img.shields.io/badge/tested-2026--12--11-brightgreen) | A full 25-episode series downloaded and merged in about 15 seconds. The provider is the server name the site gives each episode; servers not listed here show as untested. |
| **Suikora S3** | Supported | ![tested 2026-12-11](https://img.shields.io/badge/tested-2026--12--11-brightgreen) | A full 57-episode series downloaded and merged in about 3.5 minutes. Unlike S2, its streams are played directly from their host instead of through the site's proxy; the tool tells the two apart on its own. |

## Layout

```
run.py                       terminal interface (double-click)
src/sites.py                 picks the site reader for a link
src/narto/series.py          find a series on Narto Drama, read its episode list
src/suikora/series.py        find a series on Suikora, read its episode list
src/dramafren/series.py      read a series of DramaFren v2
src/narto/providers.py       site and provider status, from providers.json
src/narto/providers.json     sites and their providers: display name, status, last test date
src/media/download.py        download the episodes with ffmpeg
src/media/resume.py          .info file (resume state and errors), unfinished downloads
src/media/merge.py           merge episodes into one MP4
src/media/ffmpeg.py          ffmpeg options and process handling
src/ui/terminal.py           terminal toolkit (colors, boxes, spinner, progress bar)
CLAUDE.md                    notes for contributors (site internals, conventions)
out/<Series>.mp4             results (not tracked by git)
out/.temp/<Series>/          episodes and .info while a series is not merged yet
```

## Reporting a problem

When a download or a merge fails, the tool shows the link to the
[issue tracker](https://github.com/emnq/Solaxor/issues) and the path of the
series' `.info` file, for example `out\.temp\<Series>\.info`. Please open
an issue with:

- the series link you pasted,
- the provider shown under the title,
- that `.info` file (attach it, or paste its content).

## Disclaimer

This project is not affiliated with DramaFren, Narto Drama, Suikora or any of the
providers listed above. It only downloads streams that the site already serves
to any visitor, and does not bypass DRM. Use it for personal viewing, and
respect the terms of the sites and the rights of the content owners.
