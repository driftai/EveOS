const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const SOURCE = path.join(__dirname, '..', 'js/modules/features/data-state/data-state.capture.clone.js');
const CODE = fs.readFileSync(SOURCE, 'utf8');
const plan = {
    before: [['wikiCategories', '["old"]'], ['archive_wikiEntries', '[]']],
    after: [['wikiCategories', '["next"]'], ['next_wikiEntries', '[1]']]
};

function create(entries) {
    const data = new Map(entries);
    const localStorage = {
        get length() { return data.size; },
        key(index) { return [...data.keys()][index] ?? null; },
        getItem(key) { return data.get(key) ?? null; },
        setItem() { throw Error('Unexpected write'); },
        removeItem() { throw Error('Unexpected removal'); },
    };
    const window = {localStorage};
    vm.runInNewContext(CODE, {window}, {filename:SOURCE});
    return {data, inspect:window.EveDataStore.CaptureModules.createCaptureCloneHelpers().inspectReviewedKnowledgeProgress};
}

test('exact source, interrupted puts and destination preserve distinct raw states', () => {
    const source = create(plan.before);
    assert.equal(source.inspect(plan).progress.sourceExact, true);
    source.data.set('wikiCategories', '["next"]');
    assert.equal(source.inspect(plan).progress.remainingPuts, 1);
    source.data.set('next_wikiEntries', '[1]');
    assert.equal(source.inspect(plan).progress.remainingDeletes, 1);
    source.data.delete('archive_wikiEntries');
    assert.equal(source.inspect(plan).progress.destinationExact, true);
});

test('a reviewed knowledge plan must contain only the two complete snapshots', () => {
    const {inspect} = create(plan.before);
    for (const invalid of [{before:plan.before}, {after:plan.after}, {...plan, extra:[]}]) {
        assert.equal(inspect(invalid).reason, 'invalid-plan');
    }
    assert.equal(inspect(plan).progress.sourceExact, true);
});

test('mixed counts cannot substitute for exact bytes', () => {
    const source = create(plan.before);
    source.data.set('wikiCategories', '["next"]');
    const witness = source.inspect(plan);
    source.data.set('wikiCategories', '["old"]');
    source.data.set('next_wikiEntries', '[1]');
    assert.equal(source.inspect(plan).progress.appliedPuts, witness.progress.appliedPuts);
    assert.equal(witness.current(), false);
});

test('unknown owned bytes and premature deletion hold', () => {
    const source = create(plan.before);
    source.data.set('unexpected_wikiEntries', '[0]');
    assert.equal(source.inspect(plan).reason, 'foreign-knowledge-key');
    source.data.delete('unexpected_wikiEntries');
    source.data.delete('archive_wikiEntries');
    assert.equal(source.inspect(plan).reason, 'knowledge-delete-before-target-write');
    source.data.set('wikiCategories', '["unrelated"]');
    assert.equal(source.inspect(plan).reason, 'foreign-knowledge-value');
});

test('global aliases and unowned keys cannot create a trusted plan', () => {
    const {inspect} = create(plan.before);
    assert.equal(inspect({...plan, before:[...plan.before,['_wikiCategories','[]']]}).ok, false);
    assert.equal(inspect({...plan, after:[['outside-owner','[]']]}).ok, false);
});

test('intentional empty remains distinguishable from unreadable evidence', () => {
    const empty = create([['unrelated-key','keep']]);
    const result = empty.inspect({...plan,after:[]});
    assert.equal(result.progress.destinationExact,true);
    assert.equal(result.progress.appliedDeletes,2);
    assert.equal(empty.data.get('unrelated-key'),'keep');
});


test('renaming a legacy alias needs an independent migration plan', () => {
    const {inspect} = create([['_wikiCategories','[]']]);
    const result = inspect({before:[['_wikiCategories','[]']],after:[['wikiCategories','[]']]});
    assert.equal(result.reason,'knowledge-key-remap-held');
});
