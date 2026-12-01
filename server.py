from config import *
import config

import sys
sys.path.insert(0, server_location)
import json
import os
import hmac
import itertools
import multiprocessing
import shutil
import threading
import time
import traceback
import urllib.parse
import downloader
import autosync
import bottle
bottle.debug(True)
from bottle import route, request, post, run, template, response, static_file, abort
bottle.TEMPLATE_PATH.insert(0, server_location)

# HTTP Basic auth is opt-in. The deployment sits behind a VPN, so it is off
# unless config.py sets auth_enabled = True (and defines the credentials).
if getattr(config, 'auth_enabled', False):
    if not getattr(config, 'auth_user', None) or not getattr(config, 'auth_password', None):
        sys.exit("auth_enabled is True but config.py has no auth_user/auth_password")

    def check_auth(user, password):
        if user is None or password is None:
            return False
        user_ok = hmac.compare_digest(user.encode(), config.auth_user.encode())
        pass_ok = hmac.compare_digest(password.encode(), config.auth_password.encode())
        return user_ok and pass_ok

    bottle.install(bottle.auth_basic(check_auth, realm="tubescraper"))

pool     = multiprocessing.Pool(8)
manager  = multiprocessing.Manager()
progress = manager.dict()   # job id -> live state, written by downloader workers
control  = manager.dict()   # job id -> 'run' | 'pause' | 'cancel'
jobs     = []               # [{'id', 'pkg', 'result'}] in submission order
job_ids  = itertools.count(1)

# Vids currently queued or downloading, so a sync never enqueues a duplicate.
pending      = set()
pending_lock = threading.Lock()

AUDIO_EXTS = {'.mp3', '.m4a', '.aac', '.ogg', '.oga', '.opus', '.flac', '.wav'}
IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.webp', '.gif'}

def on_job_done(job, result):
    vid = job['pkg'].get('vid')
    with pending_lock:
        pending.discard(vid)
    if result == 'success':
        try:
            autosync.mark_downloaded(job['pkg'])
        except Exception:
            traceback.print_exc()

def submit(job):
    control[job['id']] = 'run'
    progress[job['id']] = {'status': 'queued'}
    job['result'] = pool.apply_async(
        downloader.download, (job['pkg'], progress, job['id'], control),
        callback=lambda res, job=job: on_job_done(job, res))

def enqueue(pkg):
    vid = pkg.get('vid')
    with pending_lock:
        if vid and vid in pending:
            return False
        if vid:
            pending.add(vid)
    job = {'id': next(job_ids), 'pkg': pkg}
    try:
        submit(job)
    except Exception:
        with pending_lock:
            pending.discard(vid)
        raise
    jobs.append(job)
    return True

def queued_ids():
    with pending_lock:
        return set(pending)

def is_failed(job):
    return job['result'].ready() and job['result'].get() != 'success'

def json_response(obj, status=200):
    response.status = status
    response.content_type = 'application/json'
    return json.dumps(obj)

def script_json(obj):
    # Safe to drop inside a <script> block.
    return json.dumps(obj).replace('</', '<\\/')

@route('/get_downloads', method='GET')
def get_downloads():
    snapshot = progress.copy()
    out = []
    for job in jobs:
        state = dict(snapshot.get(job['id'], {}))
        if job['result'].ready():
            result = job['result'].get()
            if result == 'success':
                state['status'] = 'done'
                state['percent'] = 100
            elif result == 'cancelled':
                state['status'] = 'cancelled'
            elif result == 'paused':
                state['status'] = 'paused'
            elif state.get('status') != 'cancelled':
                state['status'] = 'failed'
        state['ctrl'] = control.get(job['id'], 'run')
        pkg = job['pkg']
        out.append(dict(state, id=job['id'], title=pkg['title'], artist=pkg['artist'],
                        album=pkg['album'], vid=pkg['vid']))
    return json_response({'jobs': out})

@post('/clear_finished')
def clear_finished():
    for job in jobs[:]:
        if job['result'].ready():
            jobs.remove(job)
            progress.pop(job['id'], None)
            control.pop(job['id'], None)
        elif (progress.get(job['id'], {}) or {}).get('status') == 'cancelled':
            jobs.remove(job)
            progress.pop(job['id'], None)
            control.pop(job['id'], None)
    return json_response({'ok': True})

# Retries resubmit the same pkg under the same job id, so the row stays put.
@post('/retry/<job_id:int>')
def retry(job_id):
    job = next((j for j in jobs if j['id'] == job_id), None)
    if job is None:
        return json_response({'error': 'no such job'}, 404)
    with pending_lock:
        pending.add(job['pkg'].get('vid'))
    submit(job)
    return json_response({'queued': 1})

@post('/pause/<job_id:int>')
def pause(job_id):
    job = next((j for j in jobs if j['id'] == job_id), None)
    if job is None:
        return json_response({'error': 'no such job'}, 404)
    control[job_id] = 'pause'
    state = dict(progress.get(job_id, {}))
    if state.get('status') == 'queued':
        state['status'] = 'paused'
        progress[job_id] = state
    return json_response({'ok': True})

@post('/resume/<job_id:int>')
def resume(job_id):
    job = next((j for j in jobs if j['id'] == job_id), None)
    if job is None:
        return json_response({'error': 'no such job'}, 404)
    state = dict(progress.get(job_id, {}))
    if job['result'].ready():
        with pending_lock:
            pending.add(job['pkg'].get('vid'))
        submit(job)
        return json_response({'ok': True, 'queued': 1})
    control[job_id] = 'run'
    if state.get('status') == 'paused':
        state['status'] = 'queued'
        progress[job_id] = state
    return json_response({'ok': True})

@post('/cancel/<job_id:int>')
def cancel(job_id):
    job = next((j for j in jobs if j['id'] == job_id), None)
    if job is None:
        return json_response({'error': 'no such job'}, 404)
    control[job_id] = 'cancel'
    state = dict(progress.get(job_id, {}))
    if state.get('status') == 'queued':
        state['status'] = 'cancelled'
        progress[job_id] = state
    with pending_lock:
        pending.discard(job['pkg'].get('vid'))
    return json_response({'ok': True})

@post('/remove/<job_id:int>')
def remove(job_id):
    job = next((j for j in jobs if j['id'] == job_id), None)
    if job is None:
        return json_response({'error': 'no such job'}, 404)
    control[job_id] = 'cancel'
    if not job['result'].ready():
        # Let the worker see cancel; remove after it reports back.
        state = dict(progress.get(job_id, {}))
        state['status'] = 'cancelled'
        progress[job_id] = state
        with pending_lock:
            pending.discard(job['pkg'].get('vid'))
        return json_response({'ok': True, 'pending': True})
    jobs.remove(job)
    progress.pop(job_id, None)
    control.pop(job_id, None)
    with pending_lock:
        pending.discard(job['pkg'].get('vid'))
    return json_response({'ok': True})

@post('/retry_failed')
def retry_failed():
    failed = [j for j in jobs if is_failed(j)]
    for job in failed:
        with pending_lock:
            pending.add(job['pkg'].get('vid'))
        submit(job)
    return json_response({'queued': len(failed)})

@route('/', method='GET')
def index_GET():
    try:
        creators = sorted(filename for filename in os.listdir(library_location) if os.path.isdir(os.path.join(library_location,filename)))
    except OSError:
        creators = []
    for source in autosync.list_sources():
        if source.get('artist') and source['artist'] not in creators:
            creators.append(source['artist'])
    creators = sorted(creators)
    url = request.query.get('url', '')
    return template('index.tpl', base_url=base_url,
                    creators_json=script_json(creators), url_json=script_json(url))

@post('/scrape')
def scrape():
    url = request.forms.getunicode('url')
    if not url:
        return json_response({'error': 'no url provided'}, 400)
    try:
        return json_response(downloader.scrape(url))
    except Exception as e:
        return json_response({'error': str(e)}, 500)

def make_pkg(data, title, vid, track):
    artist = data.getunicode('artist')
    album  = data.getunicode('album')
    return {
       "artist": artist,
       "genre":  data.getunicode('genre') or "unspecified",
       "album":  album,
       "title":  title,
       "img":    data.getunicode('img'),
       "root":   os.path.join(os.path.join(library_location, artist), album),
       "vid":    vid,
       "url":    "https://youtube.com/watch?v=%s" % vid,
       "track":  track
    }

def bad_name(name):
    # artist/album/title each become a single path component under the library
    return (not name or name.strip() in ('.', '..')
            or any(c in name for c in ('/', '\\', '\0')))

def inside_library(path):
    try:
        lib = os.path.realpath(library_location)
        return os.path.commonpath([lib, os.path.realpath(path)]) == lib
    except ValueError:
        return False

def check_common(data):
    if not data.getunicode('artist'):
        return 'No artist specified'
    if not data.getunicode('album'):
        return 'No album specified'
    if not data.getunicode('id'):
        return 'No video ID specified'
    if bad_name(data.getunicode('artist')) or bad_name(data.getunicode('album')):
        return 'Artist/album may not contain path separators'
    if not inside_library(os.path.join(library_location, data.getunicode('artist'), data.getunicode('album'))):
        return 'Artist/album resolve outside the library'

@post('/download_playlist')
def download_playlist():
    data = request.forms
    err = check_common(data)
    if err:
        return json_response({'error': err}, 400)

    pkgs = []
    for i in range(int(data.get('n_videos') or 0)):
        if not data.get('include_%d' % i):
            continue
        title = data.getunicode('title_%d' % i)
        if bad_name(title):
            return json_response({'error': 'Bad title for track %d' % (i+1)}, 400)
        pkgs.append(make_pkg(data, title, data.get('id_%d' % i), i+1))
    queued = sum(1 for pkg in pkgs if enqueue(pkg))
    return json_response({'queued': queued})

@post('/download_video')
def download_video():
    data = request.forms
    err = check_common(data)
    if not err and not data.getunicode('title'):
        err = "No title specified"
    if not err and bad_name(data.getunicode('title')):
        err = "Title may not contain path separators"
    if err:
        return json_response({'error': err}, 400)

    enqueue(make_pkg(data, data.getunicode('title'), data.get('id'), 1))
    return json_response({'queued': 1})


# ---------------------------------------------------------------------------
# Auto-download sources
# ---------------------------------------------------------------------------

@route('/api/sources', method='GET')
def api_sources():
    state = autosync.load_state()
    return json_response({
        'sources': autosync.list_sources(),
        'status': state.get('sources', {}),
        'last_check': state.get('last_check'),
    })

@post('/api/sources/add')
def api_sources_add():
    try:
        source = autosync.add_source(request.forms)
    except ValueError as e:
        return json_response({'error': str(e)}, 400)
    return json_response({'source': source})

@post('/api/sources/<sid>/delete')
def api_sources_delete(sid):
    if not autosync.delete_source(sid):
        return json_response({'error': 'no such source'}, 404)
    return json_response({'ok': True})

@post('/api/sources/<sid>/toggle')
def api_sources_toggle(sid):
    enabled = (request.forms.get('enabled') or '').lower() in ('1', 'true', 'on', 'yes')
    source = autosync.set_enabled(sid, enabled)
    if source is None:
        return json_response({'error': 'no such source'}, 404)
    return json_response({'source': source})


# ---------------------------------------------------------------------------
# Sync runs (daily scheduler + manual refresh)
# ---------------------------------------------------------------------------

sync_lock = threading.Lock()
sync_state = {
    'running': False,
    'trigger': None,
    'started': None,
    'finished': None,
    'queued': 0,
    'new': 0,
    'results': {},
    'error': None,
}
sync_state_lock = threading.Lock()

def sync_snapshot():
    with sync_state_lock:
        return dict(sync_state)

def start_sync(trigger='manual'):
    if not sync_lock.acquire(blocking=False):
        return False
    with sync_state_lock:
        sync_state.update(running=True, trigger=trigger, started=autosync.now(),
                          finished=None, queued=0, new=0, results={}, error=None)

    def work():
        try:
            pkgs, results = autosync.plan(skip_ids=queued_ids())
            queued = 0
            for pkg in pkgs:
                if enqueue(pkg):
                    queued += 1
                    results[pkg['source_id']]['queued'] += 1
            with sync_state_lock:
                sync_state.update(queued=queued, new=len(pkgs), results=results)
            autosync.record_check(results, queued)
            print('Sync (%s): %d new, %d queued' % (trigger, len(pkgs), queued))
        except Exception as e:
            traceback.print_exc()
            with sync_state_lock:
                sync_state.update(error=str(e) or repr(e))
        finally:
            with sync_state_lock:
                sync_state.update(running=False, finished=autosync.now())
            sync_lock.release()

    threading.Thread(target=work, daemon=True, name='sync').start()
    return True

def scheduler_loop():
    # Let the server settle, then check every few minutes whether a daily run
    # is due. start_sync() no-ops if a manual check is already running.
    time.sleep(30)
    while True:
        try:
            if (getattr(config, 'auto_sync_enabled', True)
                    and autosync.due() and start_sync('scheduled')):
                print('Daily source check started')
        except Exception:
            traceback.print_exc()
        time.sleep(300)

@route('/api/sync', method='GET')
def api_sync_get():
    state = autosync.load_state()
    return json_response({'sync': sync_snapshot(), 'last_check': state.get('last_check')})

@post('/api/sync')
def api_sync_post():
    started = start_sync('manual')
    return json_response({'started': started})


# ---------------------------------------------------------------------------
# Library browsing / playback
# ---------------------------------------------------------------------------

def media_url(relpath):
    prefix = base_url if base_url.endswith('/') else base_url + '/'
    return prefix + 'media/' + urllib.parse.quote(relpath.replace(os.sep, '/'), safe='/')


def track_entry(fullpath):
    rel = os.path.relpath(fullpath, library_location)
    return {
        'name': os.path.splitext(os.path.basename(fullpath))[0],
        'file': rel.replace(os.sep, '/'),
        'url': media_url(rel),
        'size': os.path.getsize(fullpath),
    }


@route('/api/library', method='GET')
def api_library():
    artists = []
    try:
        top = sorted(os.listdir(library_location))
    except OSError:
        top = []

    for artist_name in top:
        artist_path = os.path.join(library_location, artist_name)
        if not os.path.isdir(artist_path):
            continue
        albums = []
        try:
            album_names = sorted(os.listdir(artist_path))
        except OSError:
            album_names = []
        for album_name in album_names:
            album_path = os.path.join(artist_path, album_name)
            if not os.path.isdir(album_path):
                continue
            tracks = []
            image = None
            try:
                names = sorted(os.listdir(album_path))
            except OSError:
                names = []
            for name in names:
                full = os.path.join(album_path, name)
                if not os.path.isfile(full):
                    continue
                ext = os.path.splitext(name)[1].lower()
                if ext in AUDIO_EXTS:
                    tracks.append(track_entry(full))
                elif ext in IMAGE_EXTS and image is None:
                    image = media_url(os.path.relpath(full, library_location))
            if tracks:
                albums.append({'name': album_name, 'img': image, 'tracks': tracks})
        if albums:
            artists.append({'name': artist_name, 'albums': albums})

    # Files sitting loose in the library root (no artist/album folder).
    loose = []
    for name in top:
        full = os.path.join(library_location, name)
        if (os.path.isfile(full)
                and os.path.splitext(name)[1].lower() in AUDIO_EXTS):
            loose.append(track_entry(full))
    if loose:
        artists.append({'name': 'Unsorted', 'albums': [
            {'name': 'Unsorted', 'img': None, 'tracks': loose}]})

    return json_response({'artists': artists})


def _library_target(path):
    rel = (path or '').replace('\\', '/').strip('/')
    if not rel:
        abort(400, 'Missing path')
    full = os.path.realpath(os.path.join(library_location, rel))
    if not inside_library(full):
        abort(403, 'Outside library')
    if os.path.realpath(full) == os.path.realpath(library_location):
        abort(403, 'Cannot delete library root')
    return full, rel


@post('/api/library/delete')
def api_library_delete():
    path = request.forms.getunicode('path')
    full, rel = _library_target(path)
    if not os.path.exists(full):
        abort(404, 'Not found')

    # Remove matching remembered auto-download entries so deleted files can be
    # requeued later if the source is checked again.
    with autosync._lock:
        state = autosync.load_state()
        downloaded = state.get('downloaded', {})
        prefix = rel.rstrip('/') + '/'
        removed_ids = [vid for vid, meta in list(downloaded.items())
                       if meta.get('path') == rel or str(meta.get('path', '')).startswith(prefix)]
        for vid in removed_ids:
            downloaded.pop(vid, None)
        if removed_ids:
            autosync.save_state(state)

    if os.path.isdir(full):
        shutil.rmtree(full)
    else:
        os.remove(full)

    parent = os.path.dirname(full)
    lib_root = os.path.realpath(library_location)
    while os.path.commonpath([lib_root, parent]) == lib_root and parent != lib_root:
        try:
            os.rmdir(parent)
        except OSError:
            break
        parent = os.path.dirname(parent)

    return json_response({'ok': True, 'path': rel, 'forgotten': len(removed_ids)})


@route('/media/<path:path>')
def media(path):
    full = os.path.join(library_location, path)
    if not inside_library(full) or not os.path.isfile(full):
        abort(404, 'Not found')
    return static_file(path, root=library_location, download=False)


@route('/library', method='GET')
def library_GET():
    return template('library.tpl', base_url=base_url)


threading.Thread(target=scheduler_loop, daemon=True, name='scheduler').start()

run(host='localhost', port=http_port)
