'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const ROOT = path.resolve(__dirname, '..');

function loadMismatchReport(liveLinks = {}) {
    const sandbox = {
        window: {},
        Date, Number, String, Array, Object, Set, Map, JSON,
        console: { log() {}, warn() {}, error() {} }
    };
    sandbox.window = sandbox;
    sandbox.EveOS = {
        NebulaJsonLink: {
            parseLink(uri) {
                const m = String(uri || '').match(/^eve:\/\/([^/]+)\/([^/]+)(?:\/([^/]+))?(?:\/([^/]+))?(?:\/([^/]+))?$/);
                if (!m) return { ok: false };
                const [, type, workspaceId, categoryName, folderId, bookmarkId] = m;
                const canonical = `eve://${type}/${workspaceId}${categoryName ? '/' + categoryName : ''}${folderId ? '/' + folderId : ''}${bookmarkId ? '/' + bookmarkId : ''}`;
                return { ok: true, type, workspaceId, categoryName: categoryName || '', folderId: folderId || '', bookmarkId: bookmarkId || '', canonical };
            },
            createLink(src) {
                if (!src?.type) return '';
                if (src.type === 'workspace') return `eve://workspace/${src.workspaceId}`;
                if (src.type === 'card') return `eve://card/${src.workspaceId}/${src.categoryName}`;
                if (src.type === 'folder') return `eve://folder/${src.workspaceId}/${src.categoryName}/${src.folderId}`;
                if (src.type === 'bookmark') return `eve://bookmark/${src.workspaceId}/${src.categoryName}/${src.folderId || 'root'}/${src.bookmarkId}`;
                return '';
            },
            validateLink(uri) {
                if (liveLinks[uri]) return liveLinks[uri];
                return { ok: false, errors: ['entity_not_found'], warnings: [] };
            }
        }
    };
    vm.createContext(sandbox);
    const reportPath = path.join(ROOT, 'js/modules/features/data-transfer/data-transfer.backup-mismatch-report.js');
    vm.runInContext(
        fs.readFileSync(reportPath, 'utf8'),
        sandbox,
        { filename: reportPath }
    );
    return sandbox.EveDataTransfer.BackupMismatchReportCore;
}

test('BackupMismatchReportCore escapes HTML, classifies healthy/warning/broken/recoverable records, and validates internal integrity', () => {
    const core = loadMismatchReport({
        'eve://workspace/main': { ok: true, warnings: [], resolution: { link: 'eve://workspace/main' } },
        'eve://card/main/Read': { ok: true, warnings: ['card_case_warning'], resolution: { link: 'eve://card/main/Read' } },
        'eve://folder/main/Read/f1': { ok: true, warnings: [], resolution: { link: 'eve://folder/main/Read/f1' } },
        'eve://folder/main/Read/f2': { ok: true, warnings: [], resolution: { link: 'eve://folder/main/Read/f2' } },
        'eve://bookmark/main/Read/f1/b1': { ok: true, warnings: [], resolution: { link: 'eve://bookmark/main/Read/f1/b1' } },
        'eve://bookmark/alt/Other/f1/b2': { ok: true, warnings: [], resolution: { link: 'eve://bookmark/alt/Other/f1/b2' } }
    });

    assert.equal(core.escapeHtml(`<a href="x">&'</a>`), '&lt;a href=&quot;x&quot;&gt;&amp;&#39;&lt;/a&gt;');

    const records = [
        // Healthy workspace + duplicate workspace identity/link
        core.makeRecord('ws1.json', { schema: 'eveos-workspace', entityLink: 'eve://workspace/main', workspaceId: 'main', id: 'main' }),
        core.makeRecord('ws2.json', { schema: 'eveos-workspace', entityLink: 'eve://workspace/main', workspaceId: 'main', id: 'main' }),
        // Card with validation warning + missing entity link record
        core.makeRecord('card1.json', { schema: 'eveos-card', entityLink: 'eve://card/main/Read', workspaceId: 'main', categoryName: 'Read' }),
        core.makeRecord('card2.json', { schema: 'eveos-card', workspaceId: 'main', categoryName: 'MissingLink' }),
        // Stale broken link recoverable via fallback metadata
        core.makeRecord('rec.json', { schema: 'eveos-folder-bookmark-folder', entityLink: 'eve://folder/main/Read/old', workspaceId: 'main', categoryName: 'Read', folderId: 'f1' }),
        // Folder with self-cycle parent
        core.makeRecord('cyc.json', { schema: 'eveos-bookmark-folder', entityLink: 'eve://folder/main/Read/f2', workspaceId: 'main', categoryName: 'Read', folderId: 'f2', parentId: 'f2' }),
        // Folder with missing parent
        core.makeRecord('orphan.json', { schema: 'eveos-bookmark-folder', entityLink: 'eve://folder/main/Read/f3', workspaceId: 'main', categoryName: 'Read', folderId: 'f3', parentId: 'ghost' }),
        // Bookmark with metadata mismatches + missing folder reference in backup
        core.makeRecord('bm1.json', {
            schema: 'eveos-bookmark',
            entityLink: 'eve://bookmark/main/Read/f1/b1',
            workspaceId: 'alt',
            categoryName: 'Other',
            bookmark: { id: 'b2', workspace: 'alt', category: 'Other', folderId: 'missing-f' }
        })
    ];

    const report = core.buildBackupMismatchReportFromRecords(records, {
        rootName: 'TestPack',
        scannedFiles: 8,
        manifest: { dataPack: { bookmarks: 9, cards: 9, tabs: 9 } }
    });

    assert.equal(report.ok, false);
    assert.equal(report.counts.recoverable, 1);
    assert.ok(report.counts.broken >= 3);

    const byPath = Object.fromEntries(report.records.map((r) => [r.path, r]));
    const codes = (p) => byPath[p].issues.map((i) => i.code);
    assert.ok(codes('ws1.json').includes('duplicate_entity_link_in_backup'));
    assert.ok(codes('ws1.json').includes('duplicate_entity_identity_in_backup'));
    assert.ok(codes('card1.json').includes('card_case_warning'));
    assert.ok(codes('card2.json').includes('missing_entity_link'));
    assert.ok(codes('rec.json').includes('stale_link_recoverable_by_metadata'));
    assert.ok(codes('cyc.json').includes('backup_folder_parent_self_cycle'));
    assert.ok(codes('orphan.json').includes('backup_folder_parent_missing'));
    assert.ok(codes('bm1.json').includes('backup_metadata_workspace_mismatch'));
    assert.ok(codes('bm1.json').includes('backup_metadata_card_mismatch'));
    assert.ok(codes('bm1.json').includes('backup_metadata_bookmark_mismatch'));
    assert.ok(codes('bm1.json').includes('backup_metadata_bookmark_folder_mismatch'));
    assert.ok(codes('bm1.json').includes('backup_bookmark_folder_missing'));
    assert.ok(report.issues.some((i) => i.code === 'manifest_bookmark_count_mismatch'));
    assert.ok(report.issues.some((i) => i.code === 'manifest_card_count_mismatch'));
    assert.ok(report.issues.some((i) => i.code === 'manifest_tab_count_mismatch'));

    // Pure healthy report returns ok=true.
    const healthy = core.buildBackupMismatchReportFromRecords(
        [core.makeRecord('ok.json', { schema: 'eveos-workspace', entityLink: 'eve://workspace/main', workspaceId: 'main' })],
        { rootName: 'Clean', manifest: { dataPack: { bookmarks: 0, cards: 0, tabs: 1 } } }
    );
    assert.equal(healthy.ok, true);
    assert.equal(healthy.records[0].status, 'Healthy');
});

test('data-transfer shared remap helpers parse scoped/folder targets, infer restore scopes, and extract tree roots', () => {
    const sandbox = { window: {}, JSON, Object, Array, String };
    sandbox.window = sandbox;
    vm.createContext(sandbox);
    const remapPath = path.join(ROOT, 'js/modules/features/data-transfer/data-transfer.shared.remap.helpers.js');
    vm.runInContext(
        fs.readFileSync(remapPath, 'utf8'),
        sandbox,
        { filename: remapPath }
    );
    const h = sandbox.EveDataTransfer._sharedRemapHelpers;
    const cyc = {}; cyc.self = cyc;
    assert.deepEqual(h.cloneStructuredData({ a: 1 }), { a: 1 });
    assert.equal(h.cloneStructuredData(cyc, 'fb'), 'fb');
    assert.equal(h.buildScopedCategoryKey('ws1', 'Read'), 'ws1::Read');
    assert.equal(h.buildScopedCategoryKey('', ''), 'main::Unsorted');
    assert.deepEqual(h.parseScopedCategoryKey('ws2::Watch'), { workspaceId: 'ws2', categoryName: 'Watch' });
    assert.deepEqual(h.parseScopedCategoryKey('SoloCat'), { workspaceId: 'main', categoryName: 'SoloCat' });
    assert.deepEqual(h.parseScopedCategoryKey(''), { workspaceId: 'main', categoryName: 'Unsorted' });

    assert.equal(h.buildFolderTargetId('w', 'c', 'f1'), 'w::c::f1');
    assert.equal(h.buildFolderTargetId('w', 'c', ''), 'w::c');
    assert.deepEqual(h.parseFolderTargetId('w::c::f1'), { workspaceId: 'w', categoryName: 'c', folderId: 'f1' });
    assert.deepEqual(h.parseFolderTargetId('w::c'), { workspaceId: 'w', categoryName: 'c', folderId: '' });
    assert.deepEqual(h.parseFolderTargetId('onlyFold'), { workspaceId: 'main', categoryName: 'Unsorted', folderId: 'onlyFold' });
    assert.deepEqual(h.parseFolderTargetId(''), { workspaceId: 'main', categoryName: 'Unsorted', folderId: '' });

    assert.deepEqual(h.inferRestoreScope({ metadata: { workspaceId: 'wM', categoryName: 'cM' } }), { workspaceId: 'wM', categoryName: 'cM' });
    assert.deepEqual(h.inferRestoreScope({ bookmarks: { folders: { 'wF::cF': {} } } }), { workspaceId: 'wF', categoryName: 'cF' });
    assert.deepEqual(h.inferRestoreScope({ library: { categories: { 'wL::cL': {} } } }), { workspaceId: 'wL', categoryName: 'cL' });
    assert.deepEqual(h.inferRestoreScope({}), { workspaceId: 'main', categoryName: 'Unsorted' });

    assert.equal(h.getRootFolderIdFromTree({ nodes: [{ id: 'c1', parentId: 'r1' }, { id: 'r1', parentId: '' }] }), 'r1');
    assert.equal(h.getRootFolderIdFromTree([{ id: 'only' }]), 'only');
    assert.equal(h.getRootFolderIdFromTree(null), '');
});
