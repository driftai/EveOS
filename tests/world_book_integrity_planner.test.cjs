'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');
const WB_JS = path.join(ROOT, 'tools/World-Book/app/assets/js');

function loadWorldBook() {
    let seq = 1;
    function walkVirtual(node, fn) {
        if (!node) return;
        fn(node);
        for (const child of node.children || []) walkVirtual(child, fn);
    }
    function findVirtual(root, id) {
        let hit = null;
        walkVirtual(root, (n) => { if (!hit && n.id === id) hit = n; });
        return hit;
    }
    function virtualPath(root, targetId, trail = []) {
        if (!root) return [];
        const next = [...trail, root];
        if (root.id === targetId) return next;
        for (const child of root.children || []) {
            const found = virtualPath(child, targetId, next);
            if (found.length) return found;
        }
        return [];
    }
    function isVirtualDescendant(root, candidateId, ancestorId) {
        const ancestor = findVirtual(root, ancestorId);
        if (!ancestor) return false;
        let found = false;
        walkVirtual(ancestor, (n) => { if (n.id === candidateId) found = true; });
        return found;
    }

    const WB = {
        APP_VERSION: '0.16.0',
        EVE_INJECTION_TAG: 'Injected from Eve',
        nowISO: () => '2026-12-26T00:00:00.000Z',
        makeId: (prefix) => `${prefix}-${seq++}`,
        walkVirtual,
        findVirtual,
        virtualPath,
        isVirtualDescendant,
        normalizeTags: (tags) => [...new Set((Array.isArray(tags) ? tags : []).map((t) => String(t || '').trim()).filter(Boolean))],
        createVirtualNode: (type, name, extra = {}) => ({
            id: `node-${seq++}`, type, name, children: type === 'folder' ? [] : undefined,
            links: [], tags: [], visibleTags: [], ...extra
        }),
        Canon: {
            relationDefinition: (_state, rel) => ({
                'best-friend-of': { name: 'best friend of', inverse: 'best friend of' },
                'mentor-of': { name: 'mentor of', inverse: 'student of' }
            }[rel] || null),
            normalizeState: (s) => s
        },
        Taxonomy: {
            ensureTag: (state, tag) => {
                state.taxonomy = state.taxonomy || { tags: [] };
                if (!state.taxonomy.tags.includes(tag)) state.taxonomy.tags.push(tag);
            },
            normalizeState: (s) => s
        }
    };

    const sb = {
        window: null, WorldBook: WB,
        Object, Array, Set, Map, String, Number, Boolean, Math, Date, JSON, Error, RegExp
    };
    sb.window = sb;
    vm.createContext(sb);
    for (const rel of ['links.js', 'integrity/core.js', 'integrity/rules.js', 'integration/core.js', 'integration/planner.js']) {
        const full = path.join(WB_JS, rel);
        vm.runInContext(fs.readFileSync(full, 'utf8'), sb, { filename: full });
    }
    return sb.WorldBook;
}

test('WorldBook Links normalizes lists, resolves targets/paths, and computes outgoing + incoming relations', () => {
    const WB = loadWorldBook();
    const state = {
        fileMeta: { m1: { links: [{ targetId: 'aria', relationshipType: 'mentor-of' }, { targetId: '' }] } },
        virtualRoot: {
            id: 'root', type: 'folder', name: 'World', children: [
                { id: 'leon', type: 'folder', name: 'Leon', links: [{ targetId: 'aria', relationshipType: 'mentor-of', label: 'Aria' }], children: [] },
                { id: 'aria', type: 'folder', name: 'Aria', links: [{ targetId: 'missing-id' }], children: [] },
                { id: 'ref1', type: 'file', name: 'Shortcut', nodeRole: 'reference', referenceTargetId: 'leon' }
            ]
        }
    };
    WB.Links.normalizeState(state);
    assert.equal(state.fileMeta.m1.links.length, 1);

    const ariaLinks = WB.Links.forEntry(state, 'aria');
    const incoming = ariaLinks.find((l) => l._incoming);
    const outgoing = ariaLinks.find((l) => !l._incoming);
    assert.equal(incoming.targetId, 'leon');
    assert.equal(WB.Links.relationLabel(state, incoming), 'student of');
    assert.equal(WB.Links.targetPath(state, incoming), 'World › Leon');
    assert.equal(WB.Links.targetPath(state, outgoing), 'Missing World Book target');
    assert.equal(WB.Links.displayLabel(state, outgoing), 'Missing link');

    const targets = WB.Links.collectTargets(state, 'leon');
    assert.equal(targets.some((t) => t.id === 'aria'), true);
    assert.equal(targets.some((t) => t.id === 'ref1' || t.id === 'leon'), false);
});

test('WorldBook Integrity scan flags broken refs/links, duplicates, prose mirrors, lens copies, empty owners, smart collections, scaffolding, and provenance', () => {
    const WB = loadWorldBook();
    const emptyLeaves = Array.from({ length: 12 }, (_, i) => ({ id: `sc-${i}`, type: 'file', name: `Note ${i}`, content: '' }));
    const state = {
        virtualRoot: {
            id: 'root', type: 'folder', name: 'Lex', children: [
                {
                    id: 'chars', type: 'folder', name: 'Characters', children: [
                        {
                            id: 'leon', type: 'folder', name: 'Leon Kirumi', semanticKind: 'character', canonicalId: 'same-cid',
                            links: [
                                { targetId: 'aria', relationshipType: 'best-friend-of' },
                                { targetId: 'aria', relationshipType: 'best-friend-of' },
                                { targetId: 'aria', relationshipType: 'related-to' },
                                { targetId: 'ghost-target', relationshipType: 'ally-of' }
                            ],
                            children: [
                                { id: 'leon-info', type: 'file', name: 'Info', content: 'Best friend is Aria Vance.' },
                                { id: 'leon-pledge', type: 'file', name: 'Pledge', content: '' },
                                { id: 'bad-ref', type: 'file', name: 'Broken Ref', nodeRole: 'reference', referenceTargetId: 'missing', content: 'drifted fact' }
                            ]
                        },
                        {
                            id: 'aria', type: 'folder', name: 'Aria Vance', semanticKind: 'character', canonicalId: 'same-cid',
                            children: [
                                { id: 'aria-info', type: 'file', name: 'Info', content: "Leon Kirumi's love interest and best friend is Leon Kirumi." }
                            ]
                        },
                        {
                            id: 'marcus-a', type: 'folder', name: 'Marcus Hale', semanticKind: 'character',
                            children: [{ id: 'marcus-a-info', type: 'file', name: 'Info', content: 'Leon Kirumi made a pledge.' }]
                        },
                        {
                            id: 'marcus-b', type: 'folder', name: 'Marcus Hale', semanticKind: 'character',
                            children: [{ id: 'marcus-b-info', type: 'file', name: 'Info', content: 'Duplicate home.' }]
                        }
                    ]
                },
                {
                    id: 'lens', type: 'folder', name: 'Plot Ties', children: [
                        { id: 'lens-copy', type: 'file', name: 'Aria Vance', content: 'copy under lens' }
                    ]
                },
                {
                    id: 'intro', type: 'folder', name: 'Introduced Elements', children: [
                        { id: 'intro-loc', type: 'file', name: 'Locations', content: 'Manual list' }
                    ]
                },
                {
                    id: 'd1', type: 'folder', name: 'Region', children: [{
                        id: 'd2', type: 'folder', name: 'District', children: [{
                            id: 'd3', type: 'folder', name: 'Quarter', children: [{
                                id: 'scaff', type: 'folder', name: 'Drafts', children: emptyLeaves
                            }]
                        }]
                    }]
                }
            ]
        }
    };

    const report = WB.Integrity.scan(state);
    const types = new Set(report.findings.map((f) => f.type));
    for (const expected of [
        'broken-reference', 'reference-drift', 'broken-link', 'duplicate-link', 'generic-link',
        'duplicate-canonical-id', 'duplicate-canonical-name', 'mirrored-relationship-prose',
        'lens-copy-candidate', 'empty-canonical-source', 'smart-collection-candidate',
        'possible-scaffolding', 'provenance-gap'
    ]) {
        assert.equal(types.has(expected), true, `Expected finding type: ${expected}`);
    }
    assert.equal(report.counts.total, report.findings.length);
    assert.ok(report.counts.error >= 4);
});

test('WorldBook Integration Core & Planner validate payloads, create owned folders, reject duplicates, and build templates', () => {
    const WB = loadWorldBook();
    const Core = WB.Integration.Core;
    const Planner = WB.Integration.Planner;

    const state = {
        virtualRoot: {
            id: 'root', type: 'folder', name: 'World', children: [
                { id: 'c1', type: 'folder', name: 'Characters', children: [{ id: 'f1', type: 'file', name: 'Note' }] }
            ]
        },
        integrations: { applied: [] }
    };

    assert.equal(Core.normalizePath(' World \\ Characters / Leon '), 'World/Characters/Leon');
    assert.deepEqual([...Core.pathSegments(state, 'World/Characters/Leon')], ['Characters', 'Leon']);
    assert.equal(Core.resolvePath(state, 'World/Characters/Note').node.id, 'f1');
    assert.equal(Core.resolvePath(state, 'World/Characters/Missing').missing, 'Missing');

    const changes = [];
    const createdParent = Core.ensureParents(state, ['Characters', 'NewGroup'], { id: 'inj-1', revision: 1 }, changes);
    assert.equal(createdParent.name, 'NewGroup');
    assert.equal(Core.isOwned(createdParent), true);
    assert.equal(changes.length, 1);
    assert.throws(() => Core.ensureParents(state, ['Characters', 'Note', 'Sub'], { id: 'inj-1', revision: 1 }, []), /because it is a file/);

    const tpl = Planner.template();
    assert.equal(tpl.format, Core.FORMAT);
    assert.throws(() => Planner.parsePayload({ format: 'wrong' }), /format must be/);
    assert.throws(() => Planner.parsePayload({ format: Core.FORMAT, formatVersion: 99 }), /Unsupported injection formatVersion/);
    assert.throws(() => Planner.parsePayload({ format: Core.FORMAT, formatVersion: 1, injection: { id: 'x', title: 't' }, operations: [{}] }), /stable 3–128/);

    WB.Integration.Operations = {
        applyOperations: (_next, ops) => ops.map((op) => ({ kind: op.op, path: op.path }))
    };
    const planned = Planner.plan(state, tpl);
    assert.equal(planned.changes.length, 1);
    assert.equal(planned.historyRecord.key, 'lex-focused-task@1');
    assert.equal(planned.nextState.integrations.applied.length, 1);
    assert.throws(() => Planner.plan(planned.nextState, tpl), /already applied/);
});
