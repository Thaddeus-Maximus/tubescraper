"""Auto-download from YouTube channels/playlists and podcast RSS feeds.

Sources are configured in sources.json (or through the web UI). What has been
downloaded is remembered in library_state.json so the daily check only pulls
new episodes. Both files live next to the server unless config.data_dir says
otherwise.
"""

import hashlib
import json
import os
import re
import threading
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin

import requests

from config import *
import config

try:
    import yt_dlp
except ImportError:  # podcast feeds still work without it
    yt_dlp = None

DATA_DIR     = getattr(config, 'data_dir', server_location)
SOURCES_FILE = os.path.join(DATA_DIR, 'sources.json')
STATE_FILE   = os.path.join(DATA_DIR, 'library_state.json')

SOURCE_TYPES = ('youtube', 'podcast')
AUDIO_EXTS   = ('.mp3', '.m4a', '.aac', '.ogg', '.oga', '.opus', '.wav', '.flac')
UA           = ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
                '(KHTML, like Gecko) Chrome/120 Safari/537.36')

# ElementTree needs full namespace URIs for these prefixes.
NS = {
    'itunes': 'http://www.itunes.com/dtds/podcast-1.0.dtd',
    'media':  'http://search.yahoo.com/mrss/',
}

_lock = threading.RLock()


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def safe_name(name, fallback='untitled'):
    """A single path component that is safe on Windows and POSIX."""
    name = (name or '').strip()
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', ' ', name)
    name = re.sub(r'\s+', ' ', name).strip(' .')
    if name in ('', '.', '..'):
        name = fallback
    return name[:120]


def _read_json(path, default):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except Exception as e:
        print('Could not read %s: %r' % (path, e))
        return default


def _write_json(path, obj):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
        f.write('\n')
    os.replace(tmp, path)


def _slug(text):
    s = re.sub(r'[^a-z0-9]+', '-', (text or '').lower()).strip('-')
    return s[:40] or 'source'


def _unique_id(base, taken):
    sid = base
    n = 2
    while sid in taken:
        sid = '%s-%d' % (base, n)
        n += 1
    return sid


def looks_like_feed(url):
    u = (url or '').lower()
    return bool(re.search(r'(\bfeed\b|\brss\b|\.xml($|[?#])|\.rss($|[?#]))', u))


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------

def list_sources():
    with _lock:
        data = _read_json(SOURCES_FILE, [])
    return data if isinstance(data, list) else []


def save_sources(sources):
    with _lock:
        _write_json(SOURCES_FILE, sources)


def add_source(data):
    """Validate a submitted form and append it to sources.json."""
    url = (data.get('url') or '').strip()
    artist = safe_name(data.get('artist'), '')
    album = safe_name(data.get('album'), '') or artist
    kind = (data.get('type') or 'auto').strip().lower()
    genre = safe_name(data.get('genre'), '')

    if not url:
        raise ValueError('No URL given')
    if not re.match(r'^https?://', url, re.I):
        raise ValueError('URL must start with http:// or https://')
    if not artist:
        raise ValueError('A name/artist is required')

    if kind in ('', 'auto'):
        kind = 'podcast' if looks_like_feed(url) else 'youtube'
    if kind not in SOURCE_TYPES:
        raise ValueError('Unknown source type: %s' % kind)

    try:
        limit = int(data.get('limit') or 20)
    except (TypeError, ValueError):
        limit = 20
    limit = max(1, min(limit, 200))

    if not genre:
        genre = 'podcast' if kind == 'podcast' else 'unspecified'

    with _lock:
        sources = list_sources()
        if any(s.get('url') == url for s in sources):
            raise ValueError('That URL is already a source')
        src = {
            'id':     _unique_id(_slug(artist), {s.get('id') for s in sources}),
            'type':   kind,
            'url':    url,
            'artist': artist,
            'album':  album,
            'genre':  genre,
            'limit':  limit,
            'enabled': True,
        }
        sources.append(src)
        save_sources(sources)
    return src


def delete_source(sid):
    with _lock:
        sources = list_sources()
        remaining = [s for s in sources if s.get('id') != sid]
        if len(remaining) == len(sources):
            return False
        save_sources(remaining)

        state = load_state()
        state.get('sources', {}).pop(sid, None)
        save_state(state)
    return True


def set_enabled(sid, enabled):
    with _lock:
        sources = list_sources()
        found = None
        for s in sources:
            if s.get('id') == sid:
                s['enabled'] = bool(enabled)
                found = s
        if found is None:
            return None
        save_sources(sources)
    return found


# ---------------------------------------------------------------------------
# State / history
# ---------------------------------------------------------------------------

def load_state():
    state = _read_json(STATE_FILE, {})
    if not isinstance(state, dict):
        state = {}
    state.setdefault('downloaded', {})
    state.setdefault('sources', {})
    state.setdefault('last_check', None)
    return state


def save_state(state):
    with _lock:
        _write_json(STATE_FILE, state)


def mark_downloaded(pkg):
    """Remember a successful download so later checks skip it."""
    vid = pkg.get('vid')
    if not vid:
        return
    title = pkg.get('title')
    root = pkg.get('root') or os.path.join(
        library_location, pkg.get('artist') or '', pkg.get('album') or '')
    path = os.path.join(root, (title or str(vid)) + '.mp3')
    try:
        rel = os.path.relpath(path, library_location).replace(os.sep, '/')
    except ValueError:
        rel = path
    with _lock:
        state = load_state()
        state['downloaded'][str(vid)] = {
            'path':   rel,
            'title':  title,
            'artist': pkg.get('artist'),
            'album':  pkg.get('album'),
            'source': pkg.get('source_id'),
            'at':     now(),
        }
        save_state(state)


def record_check(results, queued):
    with _lock:
        state = load_state()
        stamp = now()
        state['last_check'] = stamp
        for sid, r in results.items():
            st = state['sources'].setdefault(sid, {})
            st.update(
                last_run=stamp,
                last_status=r.get('status', 'error'),
                last_error=r.get('error'),
                last_seen=r.get('seen'),
                last_new=r.get('new'),
                last_queued=r.get('queued', 0),
            )
        save_state(state)


def due():
    """True when the scheduled interval has elapsed since the last check."""
    interval = float(getattr(config, 'auto_check_hours', 24))
    last = load_state().get('last_check')
    if not last:
        return True
    try:
        dt = datetime.fromisoformat(last)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
    except Exception:
        return True
    return (datetime.now(timezone.utc) - dt).total_seconds() >= interval * 3600


# ---------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------

def fetch_source(source):
    if source.get('type') == 'podcast':
        return fetch_podcast(source)
    return fetch_youtube(source)


def normalize_youtube_url(url):
    u = (url or '').rstrip('/')
    if re.search(r'/(videos|shorts|streams|playlists|featured)$', u):
        return u
    if re.search(r'/(@[^/]+|channel/[^/]+|c/[^/]+|user/[^/]+)$', u):
        return u + '/videos'
    return url


def _best_thumb(info):
    thumbs = info.get('thumbnails') or []
    for t in reversed(thumbs):
        if t.get('url'):
            return t['url']
    return info.get('thumbnail')


def fetch_youtube(source):
    if yt_dlp is None:
        raise RuntimeError('yt-dlp is not installed')
    limit = int(source.get('limit') or 20)
    url = normalize_youtube_url(source.get('url'))
    opts = {
        'quiet': True,
        'no_warnings': True,
        'skip_download': True,
        'extract_flat': 'in_playlist',
        'playlistend': limit,
        'ignoreerrors': True,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    if not info:
        raise RuntimeError('yt-dlp returned no info')

    raw = info.get('entries') if 'entries' in info else [info]
    entries = []
    for e in raw or []:
        if not e or e.get('_type') == 'playlist':
            continue
        vid = e.get('id')
        if not vid:
            continue
        entries.append({
            'id':    str(vid),
            'title': e.get('title') or str(vid),
            'url':   'https://www.youtube.com/watch?v=%s' % vid,
            'img':   _best_thumb(e),
        })
    return entries[:limit]


def _text(node, path):
    found = node.find(path) if node is not None else None
    if found is None or found.text is None:
        return None
    return found.text.strip()


def _rss_image(item, channel):
    for node in (item, channel):
        if node is None:
            continue
        img = node.find('itunes:image', NS)
        if img is not None and img.get('href'):
            return img.get('href')
        thumb = node.find('media:thumbnail', NS)
        if thumb is not None and thumb.get('url'):
            return thumb.get('url')
        std = node.find('image/url')
        if std is not None and std.text:
            return std.text.strip()
    return None


def _stable_id(source_id, value):
    return hashlib.sha1(('%s|%s' % (source_id, value)).encode('utf-8')).hexdigest()[:16]


def _looks_audio(url):
    return bool(re.search(r'\.(mp3|m4a|aac|ogg|oga|opus|wav|flac)(?=$|[?#])',
                          (url or '').lower()))


def _date_key(value):
    if not value:
        return 0.0
    try:
        return parsedate_to_datetime(value).timestamp()
    except Exception:
        return 0.0


def fetch_podcast(source):
    limit = int(source.get('limit') or 20)
    r = requests.get(source.get('url'), timeout=30, headers={'User-Agent': UA})
    r.raise_for_status()
    root = ET.fromstring(r.content)
    channel = root.find('channel')
    if channel is None:
        channel = root

    entries = []
    for item in channel.findall('item'):
        enc = item.find('enclosure')
        url = enc.get('url') if enc is not None else None
        if not url:
            content = item.find('media:content', NS)
            if content is not None:
                url = content.get('url')
        if not url:
            continue
        url = urljoin(source.get('url') or '', url)
        kind = (enc.get('type') if enc is not None else '') or ''
        if kind and 'audio' not in kind and 'video' not in kind and not _looks_audio(url):
            continue

        guid = _text(item, 'guid') or url
        title = _text(item, 'title') or os.path.basename(url) or guid
        img = _rss_image(item, channel)
        if img:
            img = urljoin(source.get('url') or '', img)
        entries.append({
            'id':    _stable_id(source.get('id') or '', guid),
            'title': title,
            'url':   url,
            'img':   img,
            'date':  _text(item, 'pubDate'),
        })

    entries.sort(key=lambda e: _date_key(e.get('date')), reverse=True)
    return entries[:limit]


# ---------------------------------------------------------------------------
# Planning
# ---------------------------------------------------------------------------

def _resolve_existing_dir(parent, name):
    """Reuse an existing directory with the same name case-insensitively."""
    try:
        for existing in os.listdir(parent):
            if existing.lower() == name.lower() and os.path.isdir(os.path.join(parent, existing)):
                return existing
    except OSError:
        pass
    return name


def _count_tracks(root):
    try:
        names = os.listdir(root)
    except OSError:
        return 0
    return sum(1 for n in names if os.path.splitext(n)[1].lower() in AUDIO_EXTS)


def plan(skip_ids=None):
    """Fetch every enabled source and return (packages, per-source results)."""
    skip_ids = {str(x) for x in (skip_ids or ())}
    sources = [s for s in list_sources() if s.get('enabled', True)]
    downloaded = load_state().get('downloaded', {})

    pkgs = []
    results = {}

    for source in sources:
        sid = source.get('id') or _slug(source.get('artist') or source.get('url') or 'source')
        result = {'status': 'ok', 'seen': 0, 'new': 0, 'queued': 0, 'error': None}
        results[sid] = result
        try:
            entries = fetch_source(source)
        except Exception as e:
            result['status'] = 'error'
            result['error'] = str(e) or repr(e)
            print('Auto source %s failed: %r' % (sid, e))
            continue

        result['seen'] = len(entries)
        artist = _resolve_existing_dir(library_location, safe_name(source.get('artist'), 'Unknown Artist'))
        album = _resolve_existing_dir(os.path.join(library_location, artist),
                                      safe_name(source.get('album') or artist, 'Unknown Album'))
        genre = safe_name(source.get('genre'), 'unspecified')
        root = os.path.join(library_location, artist, album)

        try:
            on_disk = {n.lower() for n in os.listdir(root)}
        except OSError:
            on_disk = set()
        planned = set()
        track = _count_tracks(root)

        for entry in entries:
            vid = str(entry.get('id') or '')
            if not vid or vid in downloaded or vid in skip_ids:
                continue

            title = safe_name(entry.get('title'), vid)
            name = title + '.mp3'
            if name.lower() in planned:
                title = '%s [%s]' % (title, vid)
                name = title + '.mp3'
            if name.lower() in on_disk:
                # Already present (for example downloaded by hand earlier).
                continue

            planned.add(name.lower())
            track += 1
            result['new'] += 1
            pkgs.append({
                'artist':    artist,
                'album':     album,
                'genre':     genre,
                'title':     title,
                'root':      root,
                'vid':       vid,
                'img':       entry.get('img'),
                'url':       entry.get('url'),
                'direct':    source.get('type') == 'podcast',
                'source_id': sid,
                'track':     track,
            })

    return pkgs, results
