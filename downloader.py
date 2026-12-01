from config import *

import yt_dlp
import re
from pathlib import Path
import requests
import subprocess
from multiprocessing import Pool
import sys
import os
import glob
import time
import shutil
import traceback

from yt_dlp.postprocessor import FFmpegPostProcessor
FFmpegPostProcessor._ffmpeg_location.set('/usr/bin')

UA = ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/120 Safari/537.36')

AUDIO_EXT_RE = re.compile(r'\.(mp3|m4a|aac|ogg|oga|opus|wav|flac)(?=$|[?#])', re.I)


def all_thumbnails(*infos):
    # Every thumbnail URL yt-dlp knows about, deduped. Listed sizes are often
    # missing or wrong (and maxres may not exist), so the page measures them.
    urls = []
    for info in infos:
        for t in [{'url': info.get('thumbnail')}] + (info.get('thumbnails') or []):
            if t.get('url') and t['url'] not in urls:
                urls.append(t['url'])
    return urls


def scrape(url):
    with yt_dlp.YoutubeDL() as ydl:
        info_dict = ydl.extract_info(url, download=False)
        if 'entries' in info_dict.keys():
            # it's a playlist
            entries = [e for e in info_dict.get('entries') if e]
            return {
                'type': 'playlist',
                'id': info_dict.get('id'),
                'title': info_dict.get('title'),
                'uploader': info_dict.get('uploader'),
                'thumbnails': all_thumbnails(info_dict, *entries),
                'videos': [{
                    'id': video.get('id'),
                    'title': video.get('title'),
                    'uploader': video.get('uploader'),
                } for video in entries]
            }
        else:
            return {
                'type': 'video',
                'id': info_dict.get('id'),
                'title': info_dict.get('title'),
                'uploader': info_dict.get('uploader'),
                'thumbnails': all_thumbnails(info_dict),
            }


def _js_runtimes():
    """yt-dlp needs a JS runtime (deno or node) to solve YouTube's signature
    challenge; without one the media URLs it gets back are often 403."""
    runtimes = {}
    for name in ("deno", "node"):
        path = shutil.which(name) or next(
            (c for c in (
                os.path.expanduser("~/.deno/bin/" + name),
                "/usr/local/bin/" + name,
                "/usr/bin/" + name,
                "/snap/bin/" + name,
            ) if os.access(c, os.X_OK)), None)
        if path:
            print("Using JS runtime %s at %s" % (name, path))
            runtimes[name] = {"path": path}
    return runtimes


def _find_downloaded(vid):
    try:
        names = os.listdir(library_location)
    except OSError:
        return None
    for name in names:
        if name == vid or name.startswith(vid + '.'):
            if name.endswith(('.part', '.ytdl', '.temp')):
                continue
            full = os.path.join(library_location, name)
            if os.path.isfile(full):
                return full
    return None


def _guess_ext(url):
    m = AUDIO_EXT_RE.search(url or '')
    return '.' + m.group(1).lower() if m else '.mp3'


def _http_download(url, dest, report, attempt, check_control):
    part = dest + '.part'
    with requests.get(url, stream=True, timeout=(20, 120),
                      headers={'User-Agent': UA}) as r:
        r.raise_for_status()
        total = int(r.headers.get('Content-Length') or 0)
        done = 0
        start = time.monotonic()
        last = 0.0
        with open(part, 'wb') as f:
            for chunk in r.iter_content(256 * 1024):
                check_control()
                if not chunk:
                    continue
                f.write(chunk)
                done += len(chunk)
                now = time.monotonic()
                if now - last >= 0.5:
                    last = now
                    elapsed = max(now - start, 0.001)
                    left = (total - done) / (done / elapsed) if total and done else None
                    report(status='downloading',
                           percent=100.0 * done / total if total else None,
                           speed=done / elapsed, eta=left, attempt=attempt + 1)
    os.replace(part, dest)


def _download_direct(url, vid, report, check_control):
    """Download a direct media URL (podcast enclosure) into the library root."""
    dest = os.path.join(library_location, vid + _guess_ext(url))
    attempts = 0
    while attempts < 5:
        try:
            check_control()
            print("Direct download attempt %d: %s" % (attempts, url))
            _http_download(url, dest, report, attempts, check_control)
            return dest
        except (Cancelled, Paused):
            for leftover in (dest, dest + '.part'):
                try:
                    os.remove(leftover)
                except OSError:
                    pass
            raise
        except Exception as e:
            print("Direct download failed: %r" % e)
            attempts += 1
            for leftover in (dest, dest + '.part'):
                try:
                    os.remove(leftover)
                except OSError:
                    pass
            err = str(e) or repr(e)
            report(status='retrying', attempt=attempts + 1, error=err)
            time.sleep(5 * attempts)
    report(status='failed', error='Download failed after %d attempts: %s' % (attempts, err))
    return None


def _download_youtube(url, vid, report, check_control):
    check_control()
    with yt_dlp.YoutubeDL({"quiet": True}) as ydl_probe:
        info = ydl_probe.extract_info(url, download=False)
        formats = info.get('formats', [])
        audio_formats = [f for f in formats
                         if f.get('vcodec') == 'none' and f.get('acodec') not in (None, 'none')]
        if not audio_formats:
            audio_formats = formats

        def audio_rank(f):
            note = (f.get('format_note') or '').lower()
            lang = (f.get('language') or '').lower()
            orig = (info.get('language') or '').lower()
            pref = f.get('language_preference')
            pref = pref if isinstance(pref, (int, float)) else -9999
            is_original = ('original' in note) or (pref > 0) or (lang and orig and lang == orig)
            is_dub = ('dubbed' in note) or ('descriptive' in note)
            # Prefer original track, then non-dub, then higher language pref, then bitrate.
            return (1 if is_original else 0,
                    0 if is_dub else 1,
                    pref,
                    f.get('abr') or f.get('tbr') or 0)

        audio_formats.sort(key=audio_rank, reverse=True)
        fmt = audio_formats[0]['format_id'] if audio_formats else 'bestaudio/best'
        chosen = audio_formats[0] if audio_formats else {}
        print("Selected format:", fmt, chosen.get('language'), chosen.get('format_note'))


    attempts = 0
    ydl_opts = {
        "outtmpl": os.path.join(library_location, '%(id)s'),
        "format": fmt,
        "quiet": False,
        "no_warnings": False,
        "nooverwrites": False,
        "verbose": True,
        # A stale .part resumed against a fresh googlevideo URL gets a 403;
        # always start clean instead of resuming.
        "continuedl": False,
        "progress_hooks": [],
    }

    last_report = [0.0]

    def on_progress(d):
        check_control()
        if d.get('status') != 'downloading':
            return
        now = time.monotonic()
        if now - last_report[0] < 0.5:
            return
        last_report[0] = now
        total = d.get('total_bytes') or d.get('total_bytes_estimate')
        done = d.get('downloaded_bytes') or 0
        report(status='downloading',
               percent=100.0 * done / total if total else None,
               speed=d.get('speed'), eta=d.get('eta'), attempt=attempts + 1)

    ydl_opts["progress_hooks"].append(on_progress)

    runtimes = _js_runtimes()
    if runtimes:
        ydl_opts["js_runtimes"] = runtimes
    else:
        print("WARNING: no deno/node found on PATH; install one or downloads may 403")

    def remove_partials():
        for f in (glob.glob(os.path.join(library_location, vid + '*.part'))
                  + glob.glob(os.path.join(library_location, vid + '*.ytdl'))):
            print("Removing stale partial:", f)
            try:
                os.remove(f)
            except OSError as e:
                print("Could not remove", f, e)

    err = 'unknown error'
    while attempts < 5:
        try:
            check_control()
            print("Attempt %d" % attempts)
            remove_partials()
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                print("Starting it")
                error_code = ydl.download(url)
                print("Finished, error code:", repr(error_code))
            break
        except (Cancelled, Paused):
            remove_partials()
            raise
        except Exception as e:
            print("Download failed: %r" % e)
            traceback.print_exc()
            attempts += 1
            err = str(e) or repr(e)
            report(status='retrying', attempt=attempts + 1, error=err)
            delay = 5 * attempts
            print("Another attempt in %ds..." % delay)
            time.sleep(delay)
    else:
        print("FAILURE")
        report(status='failed', error='Download failed after %d attempts: %s' % (attempts, err))
        return None

    oldfn = _find_downloaded(vid)
    if not oldfn:
        report(status='failed', error='Downloaded file not found')
        return None
    return oldfn


def _fetch_cover(img, root, vid):
    try:
        r = requests.get(img, timeout=30, headers={'User-Agent': UA})
        r.raise_for_status()
        if not r.content:
            return None
        path = os.path.join(root, '%s.jpg' % vid)
        with open(path, 'wb') as f:
            f.write(r.content)
        return path
    except Exception as e:
        print("Could not fetch cover art: %r" % e)
        return None


def _convert(src, dest, cover, title, artist, album, genre, track, check_control=None):
    meta = [
        '-metadata', 'title=%s' % title,
        '-metadata', 'artist=%s' % artist,
        '-metadata', 'genre=%s' % genre,
        '-id3v2_version', '3',
    ]
    if album:
        meta += ['-metadata', 'album=%s' % album]
    meta += ['-metadata', 'track=%d' % track]

    if cover:
        cmd = [
            'ffmpeg', '-y', '-i', src, '-i', cover,
            '-c:v', 'mjpeg',
            '-map', '0:a', '-map', '1:v',
            '-b:a', '128k',
            '-metadata:s:v', 'title=Album cover',
            '-metadata:s:v', 'comment=Cover (front)',
        ] + meta + [dest]
    else:
        cmd = ['ffmpeg', '-y', '-i', src, '-map', '0:a', '-b:a', '128k'] + meta + [dest]

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        while True:
            try:
                out, err = proc.communicate(timeout=1)
                break
            except subprocess.TimeoutExpired:
                if check_control:
                    try:
                        check_control()
                    except (Cancelled, Paused):
                        proc.kill()
                        proc.communicate()
                        try:
                            os.remove(dest)
                        except OSError:
                            pass
                        raise
        if proc.returncode != 0:
            tail = ((err or out) or '').strip().splitlines()
            tail = '\n'.join(tail[-25:]) if tail else 'no ffmpeg output'
            print("ffmpeg failed with exit code", proc.returncode)
            print(tail)
            try:
                os.remove(dest)
            except OSError:
                pass
            return False, 'ffmpeg exit %d\n%s' % (proc.returncode, tail)
        return True, ''
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.communicate()


class Cancelled(Exception):
    pass


class Paused(Exception):
    pass


def download(pkg, progress=None, job_id=None, control=None):
    print("downloader here!")
    print("downloading", pkg)

    # Live state for the web UI; `progress` is a Manager dict shared with server.py.
    def report(**state):
        if progress is not None:
            try:
                progress[job_id] = state
            except Exception as e:
                print("Could not report progress:", repr(e))

    def ctrl_state():
        if control is None:
            return 'run'
        try:
            return control.get(job_id, 'run')
        except Exception:
            return 'run'

    def check_control():
        state = ctrl_state()
        if state == 'cancel':
            raise Cancelled()
        if state == 'pause':
            raise Paused()

    vid = str(pkg.get('vid') or pkg.get('id') or '')
    src = None
    cover = None
    try:
        report(status='probing')
        artist = pkg.get("artist") or ""
        album = pkg.get("album") or ""
        title = pkg.get("title") or vid
        track = int(pkg.get("track") or 1)
        genre = pkg.get("genre") or "unspecified"
        root = pkg.get("root") or os.path.join(library_location, artist, album)
        img = pkg.get("img")
        direct = bool(pkg.get("direct"))
        url = pkg.get("url") or ("https://youtube.com/watch?v=%s" % vid)
        if not vid:
            raise ValueError("package has no video id")

        print(artist, title, url)
        Path(root).mkdir(parents=True, exist_ok=True)

        check_control()
        if direct:
            src = _download_direct(url, vid, report, check_control)
        else:
            src = _download_youtube(url, vid, report, check_control)
        if not src:
            if progress is None or progress.get(job_id, {}).get('status') != 'failed':
                report(status='failed', error='Download failed')
            return 'error'

        check_control()
        report(status='converting', percent=100)
        newfn = os.path.join(root, title + '.mp3')
        print(repr(src), '->', repr(newfn))

        if img:
            print("Getting image")
            cover = _fetch_cover(img, root, vid)

        check_control()
        print("Running ffmpeg")
        ok, conv_err = _convert(src, newfn, cover, title, artist, album, genre, track, check_control)
        if not ok:
            err = 'ffmpeg failed for %s\nsrc=%s\ndest=%s\n%s' % (vid, src, newfn, conv_err)
            report(status='failed', error=err)
            try:
                os.remove(src)
            except OSError:
                pass
            if cover:
                try:
                    os.remove(cover)
                except OSError:
                    pass
            return 'error'

        print("CONVERTED!", str(src), str(newfn))

        # Keep one cover per album so the library view has artwork; the rest of
        # the per-track covers are temporary.
        if cover:
            album_cover = os.path.join(root, 'album.jpg')
            if not os.path.exists(album_cover):
                try:
                    os.replace(cover, album_cover)
                    cover = None
                except OSError:
                    pass

        print("Removing old files")
        for path in (src, cover):
            if path:
                try:
                    os.remove(path)
                except OSError:
                    pass

        print("Success: %s (%s)" % (vid, title))
        return 'success'
    except Cancelled:
        report(status='cancelled', error='Cancelled by user')
        for path in (src, cover):
            if path:
                try:
                    os.remove(path)
                except OSError:
                    pass
        return 'cancelled'
    except Paused:
        report(status='paused', error='Paused by user')
        for path in (src, cover):
            if path:
                try:
                    os.remove(path)
                except OSError:
                    pass
        return 'paused'
    except Exception as e:
        print("Error downloading %s - error:" % vid)
        print(repr(e))
        tb = traceback.format_exc()
        report(status='failed', error='%s\n\n%s' % (str(e) or repr(e), tb))
        return 'error'


if __name__ == "__main__":

    failures = []

    artist = ""
    root = ""
    Path(root).mkdir(parents=True, exist_ok=True)

    pkg = []

    with open("./videos.md", "r") as f:
        for line in f.readlines():

            match = re.search(r"#+\s*([\w\s]+)", line.strip())
            if match:
                artist = match[1]
                root = "%s" % artist
                Path(root).mkdir(parents=True, exist_ok=True)
                continue

            match = re.search(r"\[([\w\s,+&!.'\"-]*)\][\S]*watch\?v=([\w+-]*)\)", line.strip())
            if match:
                if Path("%s/%s.mp3" % (artist, match[1])).exists():
                    pass
                    # print("Already Exists; Skipping: ", artist, match[1], match[2])
                else:
                    print("Queueing ", artist, match[1])
                    pkg.append({
                        "artist": artist,
                        "album": artist,
                        "title": match[1],
                        "root": root,
                        "vid": match[2],
                    })
            elif line.strip():
                print("PARSING FAILURE: ", repr(line))

    if len(pkg):

        with Pool(min(8, len(pkg))) as p:
            perfect = True
            for success, dat in zip(p.map(download, pkg), pkg):
                if not success:
                    print("FAILED to download      %s (%s)" % (dat["vid"], dat["title"]))
                    perfect = False
            if perfect:
                print("Downloaded all successfully!")
            else:
                failures.append("some")

        print("Failed to download these: ", failures)
    else:
        print("All files already downloaded.")
