/* EveOS durable workspace metadata mirror v1.
 * Scope-aware revision: one independent backup slot per page/storage context,
 * with explicit dataset switching and recovery snapshots. Browser profiles have
 * isolated web storage already; this adds path and selected-dataset separation.
 * No automatic restore or modification of bookmarks, folder data, or config.
 */
(function () {
    if (window.EveWorkspaceMetadataGuard?.mutationContract === 'acknowledged-v2') return;
    const LEGACY_KEY = 'eveWorkspaceMetadataGuardV1'; // Remains intact, read-only.
    const PREFIX = 'eveWorkspaceMetadataGuardV2:';
    const FIELDS = [
        'workspaces', 'sidebarGroups', 'sidebarOrderMode', 'sidebarManualOrder',
        'categoryOrder', 'categoryOrderByWorkspace',
        'showHiddenSidebarGroups', 'showInactiveTabs', 'unidexShowInactiveTabs',
        'unidexTabsTreeMode', 'collapsedTabs', 'sidebarFocusedGroupId', 'sidebarExpanded'
    ];
    const here = window.location || (typeof location !== 'undefined' ? location : null);
    if (!here || !here.protocol || !here.pathname) {
        console.warn('[EveWorkspaceMetadataGuard] No page location; mirror not installed');
        return;
    }
    // Query strings and cache-bust tokens do not create new browser databases.
    // The precise file path matters because file:// origin behavior varies by browser.
    const scope = String(here.protocol) + '//' + String(here.host || '') + String(here.pathname);
    const storageKey = PREFIX + encodeURIComponent(scope);
    // Small non-cryptographic name hash ONLY for a bounded IndexedDB key; scope
    // is also stored in the record and verified to detect any collision.
    let hash = 2166136261;
    for (let i = 0; i < scope.length; i++) { hash ^= scope.charCodeAt(i); hash = Math.imul(hash, 16777619); }
    const idbKey = 'eveWorkspaceMetadataGuardV2_' + (hash >>> 0).toString(16);
    let accepted = 0, skipped = 0, lastBlocked = '';
    const copy = value => JSON.parse(JSON.stringify(value));
    const log = (...args) => console.warn('[EveWorkspaceMetadataGuard]', ...args);
    function empty() {
        return {schema:'eveos.workspace-metadata.guard.v2',scope,active:'default',
            slots:{default:{label:'Default datapack',latest:null,previous:null}}};
    }
    function validRecord(record) {
        return record?.schema === 'eveos.workspace-metadata.guard.v2' && record.scope === scope &&
            record.slots && typeof record.slots === 'object' && !Array.isArray(record.slots) &&
            Object.hasOwn(record.slots,record.active) && !!record.slots[record.active];
    }
    function read() {
        try {
            const raw = JSON.parse(localStorage.getItem(storageKey) || 'null');
            return validRecord(raw) ? raw : empty();
        } catch (_) { return empty(); }
    }
    // Capture the exact local predecessor and keyed authorization before awaiting.
    // Preserve malformed local evidence and refuse fallback after an IDB failure.
    function begin() {
        const raw = localStorage.getItem(storageKey);
        const record = raw === null ? empty() : JSON.parse(raw);
        if (!validRecord(record)) throw Error('Invalid local predecessor');
        const storage = window.EveCoreStorage, runtime = window.EveStorageRuntime, db = window.IDBStore;
        const key = storage?._idbKey?.(idbKey), intent = runtime?.captureOrdinaryWriteIntent?.(key);
        return {raw,record,storage,runtime,db,key,intent};
    }
    function current(owner) {
        return !!owner.intent && window.EveCoreStorage === owner.storage && window.EveStorageRuntime === owner.runtime &&
            window.IDBStore === owner.db && owner.runtime.isOrdinaryWriteIntentCurrent(owner.intent,owner.key) &&
            !window.__eveCoreStartupHold && localStorage.getItem(storageKey) === owner.raw;
    }
    function blocked(reason) { skipped++; lastBlocked = reason; log(reason); return false; }
    const receiptKey = owner => owner.key + ':settlement-v1';
    const HEX = /^[a-f0-9]{64}$/;
    const digest = async raw => Array.from(new Uint8Array(await window.crypto.subtle.digest('SHA-256',
        new TextEncoder().encode(raw ?? ''))), octet => octet.toString(16).padStart(2,'0')).join('');
    const isReceipt = value => (value?.schema==='eveos.workspace-metadata.settlement.v1' ||
        (value?.schema==='eveos.workspace-metadata.settlement.v2' && typeof value.id==='string' && /^[a-f0-9]{32}$/.test(value.id))) &&
        value.scope===scope && typeof value.predecessor==='string' && HEX.test(value.predecessor) &&
        typeof value.acknowledged==='string' && HEX.test(value.acknowledged);
    function lockOwner(owner, task, onHold = () => false) {
        if (!current(owner) || !owner.db?.isAvailable?.() || typeof owner.db.readPair !== 'function' ||
            typeof owner.runtime.withAcknowledgedLocalGuard !== 'function' ||
            typeof navigator === 'undefined' || typeof navigator.locks?.request !== 'function') return onHold();
        return navigator.locks.request('eve.workspace.metadata.' + owner.key,{mode:'exclusive',ifAvailable:true},
            lock => lock && current(owner) ? task() : onHold());
    }
    function settle(owner, serialized, verified) {
        return owner.runtime.withAcknowledgedLocalGuard(owner.db, async () => {
            if (!current(owner) || !await verified() || !current(owner)) return false;
            try { localStorage.setItem(storageKey,serialized); }
            catch (e) { log('Local metadata mirror write refused:',e?.name || 'storage error'); return false; }
            return true;
        },owner.intent,owner.key);
    }
    async function readAcknowledgment(owner) {
        const companion=receiptKey(owner);
        const snapshot=await owner.db.readPair(owner.key,companion);
        return snapshot && [snapshot[owner.key]?.value,snapshot[companion]?.value];
    }
    async function save(owner, record) {
        const serialized = JSON.stringify(record);
        try {
            return await lockOwner(owner,async () => {
                const [predecessor,acknowledged] = await Promise.all([digest(owner.raw),digest(serialized)]);
                const receipt = {schema:'eveos.workspace-metadata.settlement.v2',scope,predecessor,acknowledged,
                    id:window.crypto.randomUUID().replaceAll('-','')};
                const ok = await owner.db.setIf(owner.key,record,previous => current(owner) &&
                    (previous === undefined || (owner.raw !== null && JSON.stringify(previous) === owner.raw)), {
                    requireSelectionAdmission:true,
                    companion:{key:receiptKey(owner),value:receipt,accept:value => value===undefined || isReceipt(value)}
                });
                if (ok !== true) return blocked('Workspace metadata durable write refused');
                return await settle(owner,serialized,async () => {
                    const pair=await readAcknowledgment(owner);
                    return !!pair && JSON.stringify(pair[0])===serialized && JSON.stringify(pair[1])===JSON.stringify(receipt);
                })
                    || blocked('Workspace metadata durable write acknowledged; local settlement held');
            },() => blocked('Workspace metadata authority or predecessor unavailable'));
        } catch (e) { return blocked('Workspace metadata write or settlement failed: '+String(e?.message || e)); }
    }
    async function readSettlement(owner) {
        if (!current(owner) || !owner.db?.isAvailable?.()) return {status:'unavailable'};
        const pair=await readAcknowledgment(owner);
        if (!pair || !current(owner) || !owner.db.isAvailable()) return {status:'unavailable'};
        const [durable,receipt]=pair;
        if (durable===undefined) return {status:receipt===undefined ? 'no-durable-copy' : 'conflict'};
        if (!validRecord(durable)) return {status:'conflict'};
        const serialized = JSON.stringify(durable);
        if (serialized===owner.raw) return {status:'current'};
        const [predecessor,acknowledged,receiptSha256] = await Promise.all([
            digest(owner.raw),digest(serialized),digest(JSON.stringify(receipt))]);
        if (!current(owner)) return {status:'unavailable'};
        if (!isReceipt(receipt) || predecessor!==receipt.predecessor || acknowledged!==receipt.acknowledged)
            return {status:'conflict'};
        return {status:'recoverable',predecessor,acknowledged,receiptSha256,serialized};
    }
    async function inspectSettlement() {
        try {
            const owner=begin();
            if (!owner.db?.isAvailable?.()) return {status:'unavailable'};
            const observed=await owner.runtime.withAcknowledgedLocalGuard(owner.db,
                ()=>readSettlement(owner),owner.intent,owner.key);
            const {serialized,...witness} = observed || {status:'unavailable'};
            return witness;
        } catch (_) { return {status:'unavailable'}; }
    }
    async function reconcileSettlement(approval) {
        if (approval?.confirmed!==true || typeof approval.predecessor!=='string' || !HEX.test(approval.predecessor) ||
            typeof approval.acknowledged!=='string' || !HEX.test(approval.acknowledged) ||
            typeof approval.receiptSha256!=='string' || !HEX.test(approval.receiptSha256)) return false;
        // Capture scalar approval before crossing a lock or a durable read.
        const {predecessor,acknowledged,receiptSha256} = approval;
        try {
            const owner = begin();
            return await lockOwner(owner,async () => {
                const expected = await readSettlement(owner);
                if (expected.status!=='recoverable' || expected.predecessor!==predecessor ||
                    expected.acknowledged!==acknowledged || expected.receiptSha256!==receiptSha256) return false;
                return await settle(owner,expected.serialized,async () => {
                    const fresh = await readSettlement(owner);
                    return fresh.status==='recoverable' && fresh.predecessor===predecessor &&
                        fresh.acknowledged===acknowledged && fresh.receiptSha256===receiptSha256 &&
                        fresh.serialized===expected.serialized;
                });
            }) === true;
        } catch (_) { return false; }
    }
    function snapshot(payload,stats,slotId,source) {
        return Object.assign({schema:'eveos.workspace-metadata.snapshot.v1',
            recordedAt:new Date().toISOString(),source:String(source || 'config-save'),
            scope,slotId,workspaceCount:stats.nodes,groupCount:stats.groups,
            bookmarkCount:stats.bookmarkCount},payload);
    }
    function build(configValue) {
        if (!configValue || !Array.isArray(configValue.workspaces)) return null;
        const payload = {};
        for (const key of FIELDS) {
            if (Object.prototype.hasOwnProperty.call(configValue, key)) payload[key] = configValue[key];
        }
        try { return copy(payload); } catch (_) { return null; }
    }
    function validate(payload) {
        if (!payload || !Array.isArray(payload.workspaces)) return null;
        const ids = new Set(), groupReferences = new Set();
        let invalid = false;
        function walk(items) {
            if (!Array.isArray(items)) { invalid = true; return; }
            for (const n of items) {
                if (!n || typeof n.id !== 'string' || !n.id || ids.has(n.id) ||
                    typeof n.name !== 'string' || !n.name.trim() || /^Recovered ws_\d+$/.test(n.name)) {
                    invalid = true; return;
                }
                ids.add(n.id);
                if (n.groupId) groupReferences.add(String(n.groupId));
                walk(n.subTabs);
                if (invalid) return;
            }
        }
        walk(payload.workspaces);
        if (invalid || !ids.has('main')) return null;
        const groups = payload.sidebarGroups === undefined ? [] : payload.sidebarGroups;
        if (!Array.isArray(groups)) return null;
        const groupIds = new Set();
        for (const g of groups) {
            if (!g || typeof g.id !== 'string' || !g.id || groupIds.has(g.id) ||
                typeof g.name !== 'string' || !g.name.trim()) return null;
            groupIds.add(g.id);
        }
        for (const ref of groupReferences) if (!groupIds.has(ref)) return null;
        const order = payload.sidebarManualOrder || {root:[],parents:{}};
        if (!Array.isArray(order.root) || !order.parents ||
            typeof order.parents !== 'object' || Array.isArray(order.parents) ||
            Object.values(order.parents).some(v => !Array.isArray(v))) return null;
        // Check ALL bookmark references, including tiny or intentionally empty test packs.
        const links = window.eveState?.links;
        if (!Array.isArray(links)) return null;
        for (const link of links) {
            if (!ids.has(String(link?.workspace || 'main'))) return null;
        }
        return {nodes:ids.size,groups:groups.length,bookmarkCount:links.length};
    }
    function idsOf(workspaces) {
        const result = new Set();
        (function walk(items) { for (const n of items || []) { result.add(n.id); walk(n.subTabs); } })(workspaces);
        result.delete('main');
        return result;
    }
    async function capture(configValue, source) {
        try {
        if (window.__eveCoreDataLoaded !== true || window.__eveCoreDataLoading === true) return false;
        const payload = build(configValue);
        const stats = validate(payload);
        if (!stats) { skipped++; lastBlocked = 'Invalid or incomplete workspace/bookmark coverage'; log(lastBlocked,source); return false; }
        const owner = begin(), record = owner.record, slot = record.slots[record.active];
        const previous = slot.latest || null;
        // This is a RELATIVE guard within this exact scoped slot, not a fixed
        // 303-tab threshold. Preserve recoverable metadata on suspicious resets.
        const oldIds = previous ? idsOf(previous.workspaces) : null;
        const newIds = idsOf(payload.workspaces);
        const overlap = oldIds?.size ? [...oldIds].filter(id => newIds.has(id)).length / oldIds.size : 1;
        if (previous && ((oldIds.size >= 2 && overlap < .5) ||
            (previous.workspaceCount >= 4 && stats.nodes < previous.workspaceCount * .75) ||
            (previous.groupCount > 0 && stats.groups === 0) ||
            (previous.bookmarkCount > 0 && stats.bookmarkCount < previous.bookmarkCount * .5))) {
            skipped++; lastBlocked = 'Suspicious shrink in active dataset; original mirror retained';
            log(lastBlocked, {scope,slot:record.active,oldNodes:previous.workspaceCount,newNodes:stats.nodes,
                oldBookmarks:previous.bookmarkCount,newBookmarks:stats.bookmarkCount});
            return false;
        }
        const samePayload = previous && previous.bookmarkCount === stats.bookmarkCount &&
            JSON.stringify(FIELDS.map(k=>previous[k])) === JSON.stringify(FIELDS.map(k=>payload[k]));
        if (!samePayload) {
            slot.previous = previous && JSON.stringify(FIELDS.map(k=>previous[k])) !==
                JSON.stringify(FIELDS.map(k=>payload[k])) ? previous : slot.previous || null;
            slot.latest = snapshot(payload,stats,record.active,source);
        }
        if (!await save(owner,record)) return false;
        if (!samePayload) accepted++;
        lastBlocked = '';
        return true;
        } catch (e) { return blocked('Workspace metadata capture failed: '+String(e?.message || e)); }
    }
    function status() {
        const record = read(), slot = record.slots[record.active];
        let legacy = false;
        try { legacy = !!JSON.parse(localStorage.getItem(LEGACY_KEY)||'null')?.latest; } catch (_) {}
        return {version:1,revision:'multi-datapack-2',scope,slotId:record.active,
            slotLabel:slot.label,savedAt:slot.latest?.recordedAt || null,
            workspaceNodes:slot.latest?.workspaceCount ?? 0,
            groups:slot.latest?.groupCount ?? 0,bookmarksAtCapture:slot.latest?.bookmarkCount ?? null,
            previousSavedAt:slot.previous?.recordedAt || null,
            slots:Object.keys(record.slots).length,legacySnapshotAvailable:legacy,
            captures:accepted,skipped,lastBlocked};
    }
    function slots() {
        const record = read();
        return Object.entries(record.slots).map(([id,slot])=>({id,label:slot.label,
            workspaceNodes:slot.latest?.workspaceCount ?? 0,bookmarksAtCapture:slot.latest?.bookmarkCount ?? null,
            savedAt:slot.latest?.recordedAt || null,active:id===record.active}));
    }
    function legacySnapshot() {
        // An explicit escape hatch for pre-upgrade backups: never auto-selected.
        try {
            const old = JSON.parse(localStorage.getItem(LEGACY_KEY) || 'null');
            const latest = old?.latest || old?.previous || null;
            return latest ? copy(latest) : null;
        } catch (_) { return null; }
    }
    function currentSnapshot() {
        const record = read(), slot = record.slots[record.active];
        return slot.latest ? copy(slot.latest) : null;
    }
    async function adoptCurrent(label) {
        if (window.__eveCoreDataLoaded !== true || window.__eveCoreDataLoading === true)
            throw Error('Core data not loaded; cannot adopt an incomplete datapack');
        const candidate = build(window.eveState?.config), stats = validate(candidate);
        if (!stats) throw Error('Incomplete datapack cannot become a baseline');
        const owner = begin(), record = owner.record;
        const name = typeof label === 'string' && label.trim() ? label.trim().slice(0,80) : 'Datapack ' + new Date().toISOString();
        const id = 'dataset-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2,7);
        if (Object.prototype.hasOwnProperty.call(record.slots,id)) return blocked('Dataset slot collision');
        record.slots[id] = {label:name,latest:snapshot(candidate,stats,id,'explicit-adopt'),previous:null};
        record.active = id;
        if (!await save(owner,record)) return false;
        accepted++; lastBlocked = '';
        return {id,label:name,workspaceNodes:stats.nodes,bookmarks:stats.bookmarkCount};
    }
    async function selectSlot(id) {
        const owner=begin(), record=owner.record;
        if (!Object.prototype.hasOwnProperty.call(record.slots,id)) throw Error('Unknown datapack slot');
        record.active = id;
        if (!await save(owner,record)) return false;
        lastBlocked = '';
        return status();
    }
    function download() {
        const record=read();
        if (!record.slots[record.active]?.latest) throw Error('No scoped metadata snapshot available');
        const blob=new Blob([JSON.stringify(record,null,2)],{type:'application/json'});
        const u=URL.createObjectURL(blob),a=document.createElement('a');
        a.href=u;a.download='EveOS-Workspace-Metadata-Scoped-'+new Date().toISOString().replace(/[:.]/g,'-')+'.json';
        document.body.appendChild(a);a.click();a.remove();
        setTimeout(()=>URL.revokeObjectURL(u),10000);
        return a.download;
    }
    window.EveWorkspaceMetadataGuard = Object.freeze({version:1,revision:'multi-datapack-2',mutationContract:'acknowledged-v2',
        capture,status,slots,currentSnapshot,legacySnapshot,adoptCurrent,selectSlot,download,
        inspectSettlement,reconcileSettlement});
})();
