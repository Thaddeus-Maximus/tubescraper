<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>tubescraper · library</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Lexend:wght@300;400;500;600&display=swap" rel="stylesheet">
<style>
:root {
    --bg:        #1d252c;
    --surface:   #252f38;
    --surface-2: #2d3943;
    --border:    #3a4752;
    --text:      #e0dbd5;
    --muted:     #9aa3ab;
    --accent:    #fece0b;
    --accent-fg: #1d252c;
    --ok:        #5cc98a;
    --err:       #f06c6c;
}
* { box-sizing: border-box; }
body {
    margin: 0;
    font-family: "Lexend", system-ui, sans-serif;
    font-weight: 300;
    font-size: 15px;
    background: var(--bg);
    color: var(--text);
}
.page {
    max-width: 64rem;
    margin: 0 auto;
    padding: 24px 16px 140px;
}
header {
    display: flex;
    align-items: center;
    gap: 16px;
    margin-bottom: 24px;
}
header h1 {
    margin: 0;
    font-size: 1.25rem;
    font-weight: 600;
    letter-spacing: 0.02em;
    white-space: nowrap;
}
header h1 span { color: var(--accent); }
header .spacer { flex: 1; }
a.back {
    color: var(--muted);
    text-decoration: none;
    font-size: 0.85rem;
    padding: 6px 10px;
    border-radius: 6px;
}
a.back:hover { color: var(--text); background: var(--surface-2); }
.muted { color: var(--muted); font-size: 0.85rem; }

.empty { color: var(--muted); text-align: center; padding: 48px 0; }

details.artist {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 8px;
    margin-bottom: 12px;
    overflow: hidden;
}
details.artist > summary {
    cursor: pointer;
    padding: 12px 16px;
    font-weight: 500;
    list-style: none;
    outline: none;
}
details.artist > summary::-webkit-details-marker { display: none; }
details.artist > summary::before {
    content: "▸";
    color: var(--muted);
    display: inline-block;
    width: 1em;
    transition: transform 0.15s;
}
details.artist[open] > summary::before { transform: rotate(90deg); }
details.artist > summary:hover { background: var(--surface-2); }
.artist-body { padding: 0 12px 12px; }

details.album {
    border-top: 1px solid var(--border);
}
details.album > summary {
    cursor: pointer;
    display: flex;
    align-items: center;
    gap: 12px;
    padding: 10px 8px;
    list-style: none;
    outline: none;
    border-radius: 6px;
}
details.album > summary::-webkit-details-marker { display: none; }
details.album > summary:hover { background: var(--surface-2); }
details.album summary .caret { color: var(--muted); width: 1em; }
details.album[open] summary .caret { transform: rotate(90deg); }
details.album summary .count { color: var(--muted); font-size: 0.8rem; }
.cover {
    width: 40px;
    height: 40px;
    border-radius: 4px;
    object-fit: cover;
    background: var(--bg);
}
.cover.blank { border: 1px solid var(--border); }

ul.tracks {
    list-style: none;
    margin: 0 0 6px;
    padding: 0 0 0 44px;
}
ul.tracks li {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 6px 10px;
    border-radius: 6px;
    cursor: pointer;
}
ul.tracks li:hover { background: var(--surface-2); }
ul.tracks li.playing { background: var(--surface-2); color: var(--accent); }
ul.tracks .num { width: 1.6em; text-align: right; color: var(--muted); font-variant-numeric: tabular-nums; font-size: 0.8rem; }
ul.tracks li.playing .num { color: var(--accent); }
ul.tracks .name { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
ul.tracks .size { color: var(--muted); font-size: 0.8rem; white-space: nowrap; }
.icon-btn {
    font: inherit;
    font-size: 0.75rem;
    color: var(--muted);
    background: transparent;
    border: 1px solid transparent;
    border-radius: 5px;
    padding: 2px 8px;
    cursor: pointer;
}
.icon-btn:hover { color: var(--err); border-color: var(--border); background: rgba(240,108,108,.08); }
details.album > summary .icon-btn { margin-left: auto; }
details.artist > summary { display: flex; align-items: center; gap: 8px; }
details.artist > summary .name { flex: 1; }

.player {
    position: fixed;
    left: 0;
    right: 0;
    bottom: 0;
    display: flex;
    align-items: center;
    gap: 14px;
    padding: 10px 16px;
    background: var(--surface);
    border-top: 1px solid var(--border);
    box-shadow: 0 -6px 20px rgba(0, 0, 0, 0.25);
}
.player[hidden] { display: none; }
.player .cover { width: 48px; height: 48px; }
.player .meta { min-width: 0; width: 250px; }
.player .meta .title { font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.player .meta .sub { color: var(--muted); font-size: 0.8rem; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.player audio { flex: 1; min-width: 200px; height: 40px; }
.player button {
    font: inherit;
    font-weight: 500;
    border-radius: 6px;
    padding: 8px 12px;
    cursor: pointer;
    border: 1px solid var(--border);
    background: transparent;
    color: var(--text);
}
.player button:disabled { opacity: 0.35; cursor: default; }
.player button:not(:disabled):hover { background: var(--surface-2); }

@media (max-width: 700px) {
    .player { flex-wrap: wrap; }
    .player .meta { width: 100%; order: 2; }
    .player audio { order: 3; }
}
</style>
</head>

<body>
<div class="page">

<header>
    <a class="back" href="{{base_url}}">← Downloads</a>
    <h1>tube<span>scraper</span> library</h1>
    <div class="spacer"></div>
    <span class="muted" id="count"></span>
</header>

<p class="empty" id="empty" hidden>No tracks in the library yet.</p>
<div id="tree"></div>

</div>

<div class="player" id="player" hidden>
    <img class="cover blank" id="np_cover" alt="">
    <div class="meta">
        <div class="title" id="np_title">Nothing playing</div>
        <div class="sub" id="np_sub"></div>
    </div>
    <audio id="audio" controls preload="metadata"></audio>
    <button id="prev" type="button" title="Previous track">⏮</button>
    <button id="next" type="button" title="Next track">⏭</button>
</div>

<script>
const BASE = '{{base_url}}';
const api = path => new URL(BASE + path, location.origin);
const $ = id => document.getElementById(id);

let queue = [];
let index = 0;
let nowAlbum = null;
let nowArtist = '';
let rowEls = [];

function el(tag, attrs, ...children) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
        if (k === 'class') e.className = v;
        else if (k in e) e[k] = v;
        else e.setAttribute(k, v);
    }
    for (const c of children) e.append(c ?? '');
    return e;
}

function fmtSize(bytes) {
    if (!bytes) return '';
    const units = ['B', 'KB', 'MB', 'GB'];
    let i = 0;
    while (bytes >= 1024 && i < units.length - 1) { bytes /= 1024; i++; }
    return bytes.toFixed(i ? 1 : 0) + ' ' + units[i];
}

function render(artists) {
    const tree = $('tree');
    tree.replaceChildren();
    rowEls = [];
    let total = 0;

    for (const artist of artists) {
        const details = el('details', { class: 'artist', open: true });
        const artistPath = artist.name === 'Unsorted' ? '' : artist.name;
        const artistSummary = el('summary', {}, el('span', { class: 'name' }, artist.name));
        if (artistPath) {
            artistSummary.append(el('button', {
                class: 'icon-btn', type: 'button', title: 'Delete artist folder',
                onclick: e => { e.preventDefault(); e.stopPropagation(); deletePath(artistPath, 'artist folder “' + artist.name + '” and all its albums'); }
            }, 'Delete'));
        }
        details.append(artistSummary);

        const body = el('div', { class: 'artist-body' });
        for (const album of artist.albums) {
            total += album.tracks.length;
            const ad = el('details', { class: 'album', open: true });
            const albumPath = artist.name === 'Unsorted' ? '' : (artist.name + '/' + album.name);
            const summary = el('summary', {},
                el('span', { class: 'caret' }, '▸'),
                album.img
                    ? el('img', { class: 'cover', src: album.img, alt: '', loading: 'lazy' })
                    : el('div', { class: 'cover blank' }),
                el('span', {}, album.name),
                el('span', { class: 'count' }, `${album.tracks.length} track${album.tracks.length === 1 ? '' : 's'}`));
            if (albumPath) {
                summary.append(el('button', {
                    class: 'icon-btn', type: 'button', title: 'Delete album folder',
                    onclick: e => { e.preventDefault(); e.stopPropagation(); deletePath(albumPath, 'album “' + album.name + '” and all its tracks'); }
                }, 'Delete'));
            }
            ad.append(summary);

            const ul = el('ul', { class: 'tracks' });
            album.tracks.forEach((track, i) => {
                const li = el('li', { title: track.file },
                    el('span', { class: 'num' }, String(i + 1)),
                    el('span', { class: 'name' }, track.name),
                    el('span', { class: 'size' }, fmtSize(track.size)),
                    el('button', {
                        class: 'icon-btn', type: 'button', title: 'Delete track',
                        onclick: e => { e.stopPropagation(); deletePath(track.file, 'track “' + track.name + '”'); }
                    }, 'Delete'));
                li.addEventListener('click', () => {
                    play(album, artist.name, i);
                });
                li._album = album;
                li._artist = artist.name;
                li._i = i;
                rowEls.push(li);
                ul.append(li);
            });
            ad.append(ul);
            body.append(ad);
        }
        details.append(body);
        tree.append(details);
    }

    $('count').textContent = total + (total === 1 ? ' track' : ' tracks');
    $('empty').hidden = total > 0;
}

function play(album, artistName, i) {
    nowAlbum = album;
    nowArtist = artistName;
    queue = album.tracks;
    index = i;
    $('player').hidden = false;
    loadCurrent();
}

function loadCurrent() {
    const t = queue[index];
    if (!t) return;
    const audio = $('audio');
    audio.src = t.url;
    audio.play().catch(() => {});
    $('np_title').textContent = t.name;
    $('np_sub').textContent = nowArtist;
    const cover = $('np_cover');
    if (nowAlbum && nowAlbum.img) {
        cover.src = nowAlbum.img;
        cover.classList.remove('blank');
    } else {
        cover.removeAttribute('src');
        cover.classList.add('blank');
    }
    markPlaying();
    document.title = t.name + ' · tubescraper';
}

function markPlaying() {
    for (const li of rowEls) {
        li.classList.toggle('playing', li._album === nowAlbum && li._i === index);
    }
    $('prev').disabled = index <= 0;
    $('next').disabled = index >= queue.length - 1;
}

$('audio').addEventListener('ended', () => {
    if (index < queue.length - 1) {
        index += 1;
        loadCurrent();
    }
});
$('prev').addEventListener('click', () => {
    if (index > 0) { index -= 1; loadCurrent(); }
});
$('next').addEventListener('click', () => {
    if (index < queue.length - 1) { index += 1; loadCurrent(); }
});
$('audio').addEventListener('error', () => {
    if ($('audio').src) $('np_sub').textContent = 'Could not load this file';
});

async function deletePath(path, label) {
    if (!confirm('Delete ' + label + '?\n\nThis removes files from disk.')) return;
    try {
        const fd = new FormData();
        fd.append('path', path);
        const r = await fetch(api('api/library/delete'), { method: 'POST', body: fd });
        let body = {};
        try { body = await r.json(); } catch (e) {}
        if (!r.ok) throw new Error(body.error || r.status + ' ' + r.statusText);
        await init();
    } catch (e) {
        alert('Delete failed: ' + e.message);
    }
}

async function init() {
    try {
        const r = await fetch(api('api/library'));
        if (!r.ok) throw new Error(r.status + ' ' + r.statusText);
        const data = await r.json();
        render(data.artists || []);
    } catch (e) {
        $('empty').hidden = false;
        $('empty').textContent = 'Could not load the library: ' + e.message;
    }
}

init();
</script>
</body>
</html>
