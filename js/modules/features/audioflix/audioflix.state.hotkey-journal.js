// Independent recovery mirror for explicit Audioflix sound hotkey assignments.
(function (ns) {
    'use strict';
    if (ns.ready) return;
    const SLOT = 'eveAudioflixHotkeyAssignmentsV1';
    const LIMIT = 10000;
    let mutations = Promise.resolve();
    const cleanId = value => String(value || '').trim().slice(0, 180);
    const cleanCombo = value => value === null ? null : String(value || '').trim().toLowerCase().slice(0, 80);
    function sanitize(value) {
        const source = value && typeof value === 'object' && !Array.isArray(value) ? value : {};
        const result = {};
        for (const [rawId, rawCombo] of Object.entries(source).slice(0, LIMIT)) {
            const id = cleanId(rawId), combo = cleanCombo(rawCombo);
            if (id && (combo === null || combo)) result[id] = combo;
        }
        return result;
    }
    function read() {
        try {
            const parsed = JSON.parse(localStorage.getItem(SLOT) || 'null');
            return parsed?.version === 1 ? sanitize(parsed.assignments) : {};
        } catch (_) { return {}; }
    }
    function write(assignments) {
        if (window.__eveCoreStartupHold) return read();
        const clean = sanitize(assignments);
        try {
            localStorage.setItem(SLOT, JSON.stringify({ version: 1, savedAt: Date.now(), assignments: clean }));
            return clean;
        } catch (_) { return clean; }
    }
    function persistMutation(update, preview) {
        if (window.__eveCoreStartupHold) return read();
        const runtime = window.EveStorageRuntime;
        const guard = runtime?.withQueuedOrdinaryFallbackGuard || runtime?.withOrdinaryFallbackGuard;
        if (!guard) {
            if (window.__eveCoreAdmissionObserved || localStorage.getItem('eve.modular.transaction.v3-seen') === '1') return read();
            return write(preview);
        }
        const next = mutations.then(() => guard(() => write(update(read()))));
        mutations = next.catch(() => {});
        return preview;
    }
    function reconcile(assignments) {
        const saved = read(), incoming = sanitize(assignments), merged = { ...incoming, ...saved };
        if (JSON.stringify(saved) !== JSON.stringify(merged)) return persistMutation(current => ({ ...incoming, ...current }), merged);
        return merged;
    }
    function record(id, combo) {
        const key = cleanId(id); if (!key) return read();
        const value = cleanCombo(combo);
        const update = current => {
            if (value === null || value) current[key] = value;
            return current;
        };
        return persistMutation(update, update(read()));
    }
    // Strict destination projection is distinct from forgiving ordinary recovery.
    const own = (obj, key) => Object.prototype.hasOwnProperty.call(obj, key);
    const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
    const validId = key => typeof key === 'string' && key !== '' && cleanId(key) === key
        && !own(Object.prototype, key) && key !== '__proto__';
    const validCombo = value => value === null || (typeof value === 'string' && value.trim() !== '' && value.trim().length <= 80);
    function strictAssignments(value, canonical = false) {
        if (!object(value)) return null;
        const entries = Object.entries(value);
        if (entries.length > LIMIT || entries.some(([key, combo]) => !validId(key) || !validCombo(combo)
            || (canonical && cleanCombo(combo) !== combo))) return null;
        return Object.fromEntries(entries.map(([key, combo]) => [key, cleanCombo(combo)]));
    }
    function hasDestinationShape(raw) {
        if (!object(raw) || !['soundboard', 'music', 'portHotkeys'].every(key => own(raw, key))
            || !Array.isArray(raw.soundboard) || !Array.isArray(raw.music) || !strictAssignments(raw.portHotkeys)) return false;
        const seen = new Set();
        for (const item of [...raw.soundboard, ...raw.music]) {
            if (!object(item) || !own(item, 'id') || !validId(item.id) || seen.has(item.id)
                || (own(item, 'hotkey') && item.hotkey !== '' && !validCombo(item.hotkey))) return false;
            seen.add(item.id);
        }
        return true;
    }
    function projectDestination(raw, soundboard, music) {
        if (!hasDestinationShape(raw)) return null;
        // Refuse a lossy cleaner result, e.g. catalog truncation, rather than certify a different target.
        if (![ [raw.soundboard, soundboard], [raw.music, music] ].every(([before, after]) =>
            before.length === after.length && before.every((item, i) => item.id === after[i].id))) return null;
        const assignments = strictAssignments(raw.portHotkeys), catalog = [];
        for (const item of [...soundboard, ...music]) {
            if (!own(assignments, item.id) && item.hotkey) assignments[item.id] = cleanCombo(item.hotkey);
            catalog.push({ id: item.id, hotkey: assignments[item.id] || '' });
        }
        if (!strictAssignments(assignments, true)) return null;
        return { assignments, catalog };
    }
    function verifyDestination(expected) {
        try {
            const wanted = strictAssignments(expected, true);
            if (!wanted) return false;
            const raw = localStorage.getItem(SLOT), envelope = JSON.parse(raw || 'null');
            if (envelope?.version !== 1 || !Number.isFinite(envelope.savedAt) || envelope.savedAt < 0) return false;
            const observed = strictAssignments(envelope.assignments, true);
            if (!observed || Object.keys(observed).length !== Object.keys(wanted).length
                || !Object.entries(wanted).every(([key, combo]) => own(observed, key) && observed[key] === combo)) return false;
            return raw === localStorage.getItem(SLOT);
        } catch { return false; }
    }
    // Raw readback is used only within a held source witness, never as write authority.
    function captureDestinationWitness(expected) {
        try {
            const raw = localStorage.getItem(SLOT);
            return typeof raw === 'string' && verifyDestination(expected) && raw === localStorage.getItem(SLOT) ? raw : null;
        } catch { return null; }
    }
    // Encode the reviewed journal bytes without accessing storage or granting write authority.
    function planDestinationWrite(expected, savedAt) {
        const assignments = strictAssignments(expected, true);
        if (!assignments || !Number.isSafeInteger(savedAt) || savedAt < 0) return null;
        return JSON.stringify({ version: 1, savedAt, assignments: Object.fromEntries(Object.entries(assignments).sort(([a], [b]) => a < b ? -1 : a > b ? 1 : 0)) });
    }
    Object.assign(ns, { ready: true, read, reconcile, merge: reconcile, record, hasDestinationShape, projectDestination, verifyDestination, captureDestinationWitness, planDestinationWrite });
})(window.EveAudioflixHotkeyJournal = window.EveAudioflixHotkeyJournal || {});
