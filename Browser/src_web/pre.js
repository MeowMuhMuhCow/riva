// pre.js – Emscripten-Vorlauf für DSA 3: Schatten über Riva (Browser-Edition)
var Module = typeof Module !== 'undefined' ? Module : {};

Module.noInitialRun = false;

Module.canvas = (function() {
    return typeof document !== 'undefined' ? document.getElementById('canvas') : null;
})();

Module.print = function(text) {
    console.log('[Riva]', text);
};

Module.printErr = function(text) {
    console.warn('[Riva-Warnung]', text);
};

function dsaEnsureDir(FS, dirPath) {
    var parts = dirPath.split('/').filter(Boolean);
    var cur = '';
    for (var i = 0; i < parts.length; i++) {
        cur += '/' + parts[i];
        try {
            FS.mkdir(cur);
        } catch (e) {}
    }
}

function dsaNormalizeSpielPath(p) {
    if (!p) return '';
    var clean = String(p).replace(/\\/g, '/').trim();
    if (clean.indexOf('/spiel/') === 0) {
        var rel = clean.slice(7).split('/').filter(Boolean).map(function(x) { return x.toUpperCase(); }).join('/');
        return '/spiel/' + rel;
    }
    clean = clean.replace(/^[A-Za-z]:\//, '').replace(/^\.?\//, '');
    var parts = clean.split('/').filter(Boolean).map(function(x) { return x.toUpperCase(); });
    return '/spiel/' + parts.join('/');
}

function dsaIsSaveFile(name) {
    if (!name || name === '.' || name === '..') return false;
    var u = name.toUpperCase();
    return (
        u.endsWith('.GAM') ||
        u.endsWith('.CHR') ||
        u === 'CHARS1.DAT' ||
        u === 'LASTGAME' ||
        u === 'EMPTY' ||
        u === 'RIVA.CFG'
    );
}

window.__dsaLazyFiles = window.__dsaLazyFiles || {};
window.__dsaMusicFiles = window.__dsaMusicFiles || {};

window.dsaLazyFileSize = function(resolvedPath) {
    var key = dsaNormalizeSpielPath(resolvedPath);
    var entry = window.__dsaLazyFiles && window.__dsaLazyFiles[key];
    if (!entry) return -1;
    if (typeof entry.byteLength === 'number') return entry.byteLength;
    if (typeof entry.size === 'number') return entry.size;
    return -1;
};

window.dsaLazyFileRead = function(resolvedPath, pos, bufPtr, cnt) {
    var key = dsaNormalizeSpielPath(resolvedPath);
    var entry = window.__dsaLazyFiles && window.__dsaLazyFiles[key];
    if (!entry) return 0;
    var heap = (typeof HEAPU8 !== 'undefined') ? HEAPU8 : Module.HEAPU8;
    if (!heap) return 0;
    if (entry instanceof Uint8Array) {
        var end = Math.min(entry.byteLength, pos + cnt);
        if (pos >= end) return 0;
        var slice = entry.subarray(pos, end);
        heap.set(slice, bufPtr >>> 0);
        return slice.byteLength;
    }
    return 0;
};

window.dsaEnsureMemfsFile = function(resolvedPath) {
    if (typeof FS === 'undefined') return false;
    var key = dsaNormalizeSpielPath(resolvedPath);
    var entry = (window.__dsaLazyFiles && window.__dsaLazyFiles[key]) ||
                (window.__dsaMusicFiles && window.__dsaMusicFiles[key]);
    if (!entry || !(entry instanceof Uint8Array)) return false;
    try {
        var st = FS.stat(key);
        if (st && st.size === entry.byteLength && st.size > 0) return true;
    } catch (e) {}
    try {
        var lastSlash = key.lastIndexOf('/');
        if (lastSlash > 0) dsaEnsureDir(FS, key.slice(0, lastSlash));
        FS.writeFile(key, entry);
        return true;
    } catch (e) {
        console.warn('[Riva] Materialisierung fehlgeschlagen:', key, e);
        return false;
    }
};

window.dsaMaterializeMusicTrack = function(resolvedPath) {
    if (typeof resolvedPath === 'number' || /^\d+$/.test(String(resolvedPath))) {
        var n = Number(resolvedPath);
        var pad = n < 10 ? ('0' + n) : String(n);
        return window.dsaEnsureMemfsFile('/spiel/MUSIC/TRACK' + pad + '.OGG');
    }
    return window.dsaEnsureMemfsFile(resolvedPath);
};

var _dsaSyncInProgress = false;
var _dsaSyncQueued = false;

window.dsaSyncSavegames = function(cb) {
    if (typeof FS === 'undefined' || !FS.syncfs) {
        if (cb) cb();
        return;
    }
    try {
        var gameEntries = [];
        try {
            gameEntries = FS.readdir('/spiel/GAMES');
        } catch (e) {}
        var seen = {};
        for (var i = 0; i < gameEntries.length; i++) {
            var name = gameEntries[i];
            if (!dsaIsSaveFile(name)) continue;
            var u = name.toUpperCase();
            if (u === 'RIVA.CFG') continue;
            seen[u] = true;
            try {
                var data = FS.readFile('/spiel/GAMES/' + name);
                FS.writeFile('/spielstand_riva/' + u, data);
            } catch (e) {}
        }
        var cfgPaths = ['/spiel/DATA/RIVA.CFG', '/spiel/RIVA.CFG'];
        for (var c = 0; c < cfgPaths.length; c++) {
            try {
                var cfgData = FS.readFile(cfgPaths[c]);
                if (cfgData && cfgData.length > 0) {
                    FS.writeFile('/spielstand_riva/RIVA.CFG', cfgData);
                    seen['RIVA.CFG'] = true;
                    break;
                }
            } catch (e) {}
        }
        var savedEntries = [];
        try {
            savedEntries = FS.readdir('/spielstand_riva');
        } catch (e) {}
        for (var j = 0; j < savedEntries.length; j++) {
            var sname = savedEntries[j];
            if (!dsaIsSaveFile(sname)) continue;
            var su = sname.toUpperCase();
            if (!seen[su] && (su.endsWith('.GAM') || su.endsWith('.CHR'))) {
                try {
                    FS.unlink('/spielstand_riva/' + sname);
                } catch (e) {}
            }
        }
    } catch (e) {
        console.warn('[Riva] Fehler beim Kopieren nach /spielstand_riva:', e);
    }

    if (_dsaSyncInProgress) {
        _dsaSyncQueued = true;
        if (cb) cb();
        return;
    }
    _dsaSyncInProgress = true;
    FS.syncfs(false, function(err) {
        _dsaSyncInProgress = false;
        if (err) {
            console.warn('[Riva] IDBFS-Speichern fehlgeschlagen:', err);
        } else {
            window._dsaLastSaveSyncTime = Date.now();
            window._dsaSaveSyncCount = (window._dsaSaveSyncCount || 0) + 1;
        }
        if (cb) cb(err);
        if (_dsaSyncQueued) {
            _dsaSyncQueued = false;
            window.dsaSyncSavegames();
        }
    });
};

Module.preRun = Module.preRun || [];
Module.preRun.push(function() {
    addRunDependency('dsa_init_fs');

    try {
        if (typeof window !== 'undefined' && typeof ENV !== 'undefined') {
            var sp = window.location ? new URLSearchParams(window.location.search) : null;
            if ((sp && sp.get('skipintro') === '1') || window.DSA_SKIP_INTRO) {
                ENV.RIVA_SKIP_INTRO = '1';
            }
            if (sp && sp.get('trace') === '1') {
                ENV.RIVA_PORT_TRACE = '1';
            }
        }
    } catch (e) {}

    dsaEnsureDir(FS, '/spiel');
    dsaEnsureDir(FS, '/spiel/DATA');
    dsaEnsureDir(FS, '/spiel/GAMES');
    dsaEnsureDir(FS, '/spiel/TEMP');
    dsaEnsureDir(FS, '/spiel/CTEMP');
    dsaEnsureDir(FS, '/spiel/MUSIC');
    dsaEnsureDir(FS, '/spielstand_riva');

    try {
        FS.mount(IDBFS, {}, '/spielstand_riva');
    } catch (e) {
        console.warn('[Riva] IDBFS-Mount fehlgeschlagen:', e);
    }

    var files = window.DSA_GAME_FILES || {};
    var names = Object.keys(files);
    for (var i = 0; i < names.length; i++) {
        var rawName = names[i];
        var clean = rawName.replace(/\\/g, '/').replace(/^\/+/, '');
        var parts = clean.split('/').filter(Boolean);
        if (parts.length === 0) continue;
        var upperParts = parts.map(function(p) { return p.toUpperCase(); });
        var targetPath = '/spiel/' + upperParts.join('/');
        var parentDir = '/spiel' + (upperParts.length > 1 ? '/' + upperParts.slice(0, -1).join('/') : '');
        dsaEnsureDir(FS, parentDir);

        var buf = files[rawName];
        var baseName = upperParts[upperParts.length - 1];
        var isMusicOgg = upperParts[0] === 'MUSIC' && baseName.endsWith('.OGG');
        var isLargeReadOnly = (
            buf && buf.byteLength >= 524288 &&
            baseName !== 'RIVA.EXE' &&
            (baseName.endsWith('.ALF') || baseName.endsWith('.SMK') || baseName.endsWith('.GOG'))
        );

        try {
            if (isMusicOgg) {
                window.__dsaMusicFiles[targetPath] = buf;
                FS.writeFile(targetPath, new Uint8Array(0));
            } else if (isLargeReadOnly) {
                window.__dsaLazyFiles[targetPath] = buf;
                FS.writeFile(targetPath, new Uint8Array(0));
            } else {
                FS.writeFile(targetPath, buf);
            }
        } catch (e) {
            console.warn('[Riva] Konnte Datei nicht schreiben:', targetPath, e);
        }
        delete files[rawName];
    }
    window.DSA_GAME_FILES = null;

    // 0-Byte-Platzhalter fuer bereits vorab registrierte Lazy-/Musik-Dateien anlegen
    var lazyKeys = Object.keys(window.__dsaLazyFiles || {});
    for (var lk = 0; lk < lazyKeys.length; lk++) {
        var lPath = lazyKeys[lk];
        var lSlash = lPath.lastIndexOf('/');
        if (lSlash > 0) dsaEnsureDir(FS, lPath.slice(0, lSlash));
        try {
            FS.stat(lPath);
        } catch (e) {
            try { FS.writeFile(lPath, new Uint8Array(0)); } catch (e2) {}
        }
    }
    var musicKeys = Object.keys(window.__dsaMusicFiles || {});
    for (var mk = 0; mk < musicKeys.length; mk++) {
        var mPath = musicKeys[mk];
        var mSlash = mPath.lastIndexOf('/');
        if (mSlash > 0) dsaEnsureDir(FS, mPath.slice(0, mSlash));
        try {
            FS.stat(mPath);
        } catch (e) {
            try { FS.writeFile(mPath, new Uint8Array(0)); } catch (e2) {}
        }
    }

    try {
        FS.writeFile('/spiel/PROBEN.CSV', '');
    } catch (e) {}

    try {
        FS.chdir('/spiel');
    } catch (e) {}

    FS.syncfs(true, function(err) {
        if (err) {
            console.warn('[Riva] IDBFS-Laden fehlgeschlagen:', err);
        } else {
            try {
                var saved = FS.readdir('/spielstand_riva');
                for (var j = 0; j < saved.length; j++) {
                    var sname = saved[j];
                    if (!dsaIsSaveFile(sname)) continue;
                    var data = FS.readFile('/spielstand_riva/' + sname);
                    if (data && data.length > 0) {
                        var su = sname.toUpperCase();
                        if (su === 'RIVA.CFG') {
                            var kaputt1711 = [
                                0x15, 0x00, 0x01, 0x00, 0x64, 0x00, 0x00, 0x01, 0x50, 0x40, 0x01, 0x01, 0x02, 0x01, 0x00, 0x01,
                                0x01, 0x01, 0x00, 0x00, 0x7f, 0x00, 0x00, 0x01, 0x00, 0x02, 0x00, 0x03, 0x00, 0x04, 0x00, 0x05,
                                0x00, 0x06, 0x00, 0x07, 0x00, 0x08, 0x00, 0x09, 0x00, 0x0a, 0x00, 0x0b, 0x00, 0x0c, 0x00, 0x0d,
                                0x00, 0x0e, 0x00, 0x0f, 0x00, 0x10, 0x00, 0x11, 0x00, 0x12, 0x00, 0x13, 0x00, 0x14, 0x00, 0x15,
                                0x00
                            ];
                            if (data.length === kaputt1711.length) {
                                var exactMatch = true;
                                for (var kb = 0; kb < kaputt1711.length; kb++) {
                                    if (data[kb] !== kaputt1711[kb]) { exactMatch = false; break; }
                                }
                                if (exactMatch) {
                                    data[3] = 0x01;
                                    try { FS.writeFile('/spielstand_riva/RIVA.CFG', data); } catch (e2) {}
                                }
                            }
                            FS.writeFile('/spiel/DATA/RIVA.CFG', data);
                            FS.writeFile('/spiel/RIVA.CFG', data);
                        } else {
                            FS.writeFile('/spiel/GAMES/' + su, data);
                        }
                    }
                }
            } catch (e) {
                console.warn('[Riva] Spielstand-Übernahme:', e);
            }
        }
        removeRunDependency('dsa_init_fs');
    });
});
