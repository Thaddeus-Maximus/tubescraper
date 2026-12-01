# TUBESCRAPER

Download YouTube videos/playlists as tagged MP3s, keep YouTube channels and
podcast feeds synced automatically, and play the resulting library in the
browser.

## Setup

Copy `config.example.py` to `config.py` and edit it:

```python
server_location  = os.path.dirname(os.path.abspath(__file__))
library_location = '/srv/music'   # library root: <artist>/<album>/<title>.mp3
http_port        = 8080
```

Then run `python server.py` and open `http://localhost:8080/`.

`config.py`, `sources.json` and `library_state.json` are gitignored.

## Authentication

Auth is **off** by default. The intended deployment is behind a VPN. To turn
the old HTTP Basic auth back on, set this in `config.py`:

```python
auth_enabled = True
auth_user     = 'me'
auth_password = 'secret'
```

## Auto-download from channels and podcasts

The **Auto-download** card on the main page manages sources. A source is a
YouTube channel/playlist URL or a podcast RSS feed, plus the artist and album
folder it should be saved into. You can also edit `sources.json` directly
(see `sources.example.json`); the web UI is just a front-end for that file.

Each source has a `limit`: how many of the newest items to look at per check.
Already-downloaded items are remembered by video ID (or feed GUID), so repeated
checks only fetch new episodes.

A background thread checks every `auto_check_hours` (default 24). **Check now**
runs the same check immediately. New items are queued through the normal
download table, where progress and retries behave as before.

Notes:

- Existing files are skipped. If a file with the same title already exists in
  the album folder it is treated as already downloaded.
- For podcasts, the audio enclosure URL is fetched directly. For YouTube,
  `yt-dlp` selects the best audio-only format.
- `sources.json` lives next to `server.py` unless `data_dir` is set in
  `config.py`. Download history is `library_state.json`.

## Library / playback

`/library` shows the library as an artist → album → track tree. Click a track
to play it; the player can skip forward/back within the album and advances
automatically. Files are streamed from `/media/<path>` with HTTP range support,
so seeking works.

## Headless use

`downloader.py` still works as a script and downloads everything listed in
`videos.md` (it skips files that already exist).
