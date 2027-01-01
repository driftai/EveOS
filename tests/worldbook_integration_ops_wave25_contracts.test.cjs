'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

test('World-Book integration/operations.js: all 10 operations, link resolution, ownership & protected override guards', () => {
    let seq = 0;
    const normalizeTags = (arr) => [...new Set((Array.isArray(arr) ? arr : []).map((t) => String(t || '').trim()).filter(Boolean))];
    const normalizeName = (s) => String(s || '').trim().toLowerCase();

    function findNode(root, id, parent = null) {
        if (root.id === id) return { node: root, parent };
        for (const c of root.children || []) {
            const hit = findNode(c, id, root);
            if (hit) return hit;
        }
        return null;
    }
    function pathOf(root, targetId, trail = []) {
        const next = [...trail, root];
        if (root.id === targetId) return next;
        for (const c of root.children || []) {
            const hit = pathOf(c, targetId, next);
            if (hit) return hit;
        }
        return null;
    }

    const OWNER_TAG = 'eve-injected';
    const Core = {
        OWNER_TAG,
        normalizeName,
        normalizePath: (p) => String(p || '').replace(/^\/+|\/+$/g, '').replace(/\/+/g, '/'),
        pathSegments: (_state, p) => Core.normalizePath(p).split('/').filter(Boolean),
        childMatches: (parent, name) => (parent.children || []).filter((c) => normalizeName(c.name) === normalizeName(name)),
        resolvePath: (state, rawPath) => {
            const segs = Core.pathSegments(state, rawPath);
            let cur = state.virtualRoot;
            let parent = null;
            for (const seg of segs) {
                const hit = (cur.children || []).find((c) => normalizeName(c.name) === normalizeName(seg));
                if (!hit) return { node: null, parent: cur };
                parent = cur;
                cur = hit;
            }
            return { node: cur, parent };
        },
        pathForNode: (state, node) => {
            const trail = pathOf(state.virtualRoot, node.id) || [];
            return trail.slice(1).map((n) => n.name).join('/');
        },
        isOwned: (node) => (node.tags || []).some((t) => normalizeName(t) === OWNER_TAG),
        markOwned: (node, injection) => {
            node.tags = normalizeTags([...(node.tags || []), OWNER_TAG]);
            node._ownedBy = injection.title;
        },
        makeOwnedNode: (type, name, injection) => ({
            id: `n_${++seq}`,
            type,
            name,
            tags: [OWNER_TAG],
            sharedTags: [],
            visibleTags: [],
            links: [],
            children: type === 'folder' ? [] : undefined,
            updatedAt: '2026-12-31T00:00:00Z',
            _ownedBy: injection.title,
        }),
        ensureParents: (state, segs, injection, changes) => {
            let cur = state.virtualRoot;
            for (const seg of segs) {
                let next = (cur.children || []).find((c) => normalizeName(c.name) === normalizeName(seg));
                if (!next) {
                    next = Core.makeOwnedNode('folder', seg, injection);
                    cur.children.push(next);
                    changes.push({ kind: 'create-folder', path: Core.pathForNode(state, next) });
                }
                cur = next;
            }
            return cur;
        },
    };

    let canonNormalized = 0;
    const ctx = vm.createContext({
        Object, Array, Set, Map, String, Number, Boolean, JSON, Error,
        WorldBook: {
            nowISO: () => '2027-01-01T00:00:00Z',
            makeId: (p) => `${p}_${++seq}`,
            normalizeTags,
            moveVirtualTo: (root, nodeId, destId, index) => {
                const src = findNode(root, nodeId);
                const dst = findNode(root, destId);
                src.parent.children = src.parent.children.filter((c) => c.id !== nodeId);
                dst.node.children.splice(index, 0, src.node);
            },
            Links: { normalizeList: (list) => (Array.isArray(list) ? list : []) },
            Taxonomy: {
                createStatus: (state, name) => {
                    const def = { id: `st_${++seq}`, name };
                    state.statusDefinitions.push(def);
                    return def;
                },
            },
            Canon: {
                createReference: (target, alias, source) => ({
                    id: `ref_${++seq}`, type: 'file', nodeRole: 'reference',
                    referenceTargetId: target.id, name: alias || target.name, source, tags: [],
                }),
                normalizeState: () => { canonNormalized += 1; },
            },
            Integration: { Core },
        },
    });
    ctx.window = ctx;
    const abs = path.join(ROOT, 'tools/World-Book/app/assets/js/integration/operations.js');
    vm.runInContext(fs.readFileSync(abs, 'utf8'), ctx, { filename: abs });

    const ops = ctx.WorldBook.Integration.Operations;
    const protectedNote = {
        id: 'prot_1', type: 'file', name: 'ManualLore', tags: ['Handwritten'],
        sharedTags: [], visibleTags: ['Handwritten'], updatedAt: '2026-12-01T00:00:00Z',
    };
    const state = {
        statusDefinitions: [{ id: 'canon', name: 'Canon' }],
        relationshipDefinitions: [{ id: 'related-to' }, { id: 'ally-of' }],
        virtualRoot: { id: 'root', type: 'folder', name: 'Root', children: [protectedNote] },
    };
    const injection = { title: 'Batch 1' };

    // Full multi-operation transaction: upsert folder+files, patch, move, rename, status, classify, provenance, relationship, reference, smart-collection
    const changes = ops.applyOperations(state, [
        { op: 'upsert', path: 'World/Archive', type: 'folder', open: true, shareTags: ['Region'], showTags: ['Region'] },
        { op: 'create', path: 'World/Heroes/Aria', type: 'file', status: 'canon', content: 'Hero bio', addTags: ['Hero', 'DropMe'], removeTags: ['DropMe'], provenance: { source: 'Ch 1', verified: true }, links: [{ targetPath: 'World/Archive', label: 'Archive' }] },
        { op: 'patch', path: 'World/Heroes/Aria', notes: 'Updated hero bio', hideTags: ['Hero'] },
        { op: 'create-status', name: 'Mythic', id: 'mythic', color: '#f0a', description: 'Legend tier' },
        { op: 'create-status', name: 'Canon' }, // already exists branch
        { op: 'classify', path: 'World/Heroes/Aria', semanticKind: 'character' },
        { op: 'provenance', path: 'World/Heroes/Aria', provenance: { book: 'Vol 2' } },
        { op: 'relationship', sourcePath: 'World/Heroes/Aria', targetPath: 'World/Archive', relationshipType: 'ally-of', label: 'Home' },
        { op: 'reference', parentPath: 'World/Archive', targetPath: 'World/Heroes/Aria', alias: 'Aria Shortcut', relationshipType: 'ally-of' },
        { op: 'smart-collection', path: 'World/SmartAllies', rule: { relationshipTargetPath: 'World/Archive' } },
        { op: 'rename', path: 'World/Heroes/Aria', newName: 'AriaPrime' },
        { op: 'move', path: 'World/Heroes/AriaPrime', destinationPath: 'World/Archive', position: 'start' },
    ], injection);

    assert.equal(canonNormalized, 1);
    assert.ok(changes.some((c) => c.kind === 'create-file'));
    assert.ok(changes.some((c) => c.kind === 'create-status'));
    assert.ok(changes.some((c) => c.kind === 'classify'));
    assert.ok(changes.some((c) => c.kind === 'relationship'));
    assert.ok(changes.some((c) => c.kind === 'reference'));
    assert.ok(changes.some((c) => c.kind === 'smart-collection'));
    assert.ok(changes.some((c) => c.kind === 'rename'));
    assert.ok(changes.some((c) => c.kind === 'move'));

    const movedAria = Core.resolvePath(state, 'World/Archive/AriaPrime').node;
    assert.ok(movedAria);
    assert.equal(movedAria.semanticKind, 'character');
    assert.equal(movedAria.provenance.book, 'Vol 2');
    assert.equal(movedAria.links.length, 2); // pending link + typed relationship
    assert.ok(Core.resolvePath(state, 'World/SmartAllies').node.collectionRule.relationshipTargetId);

    // Guards: protected entry rejection, stale expectedUpdatedAt rejection, valid overrideProtected succeeds
    assert.throws(() => ops.applyOperations(state, [{ op: 'patch', path: 'ManualLore', notes: 'nope' }], injection), /Protected entry/);
    assert.throws(() => ops.applyOperations(state, [{ op: 'patch', path: 'ManualLore', notes: 'nope', overrideProtected: true, expectedUpdatedAt: 'wrong' }], injection), /stale/i);
    ops.applyOperations(state, [{ op: 'patch', path: 'ManualLore', notes: 'allowed', overrideProtected: true, expectedUpdatedAt: '2026-12-01T00:00:00Z' }], injection);
    assert.equal(protectedNote.content, 'allowed');

    // Validation guards: content+notes conflict, unsupported op, invalid rename slash, unknown relationship
    assert.throws(() => ops.applyOperations(state, [{ op: 'patch', path: 'ManualLore', content: 'a', notes: 'b' }], injection), /not both/i);
    assert.throws(() => ops.applyOperations(state, [{ op: 'explode' }], injection), /Unsupported operation/);
    assert.throws(() => ops.applyOperations(state, [{ op: 'rename', path: 'ManualLore', newName: 'a/b' }], injection), /one entry name/);
    assert.throws(() => ops.applyOperations(state, [{ op: 'relationship', sourcePath: 'ManualLore', targetPath: 'World/Archive', relationshipType: 'nonexistent' }], injection), /Unknown relationship/);
});
