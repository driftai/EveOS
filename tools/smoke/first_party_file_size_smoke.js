const fs = require('fs');
const path = require('path');

const REPO_ROOT = path.resolve(__dirname, '..', '..');
const MAX_LINES = 450;
const HEADROOM_LINES = 400;
const CODE_EXTENSIONS = new Set([
    '.js', '.mjs', '.cjs', '.css', '.html', '.py', '.ps1', '.bat'
]);
const EXCLUDED_DIRECTORIES = new Set([
    '.git', '.venv', 'venv', 'env', '.youtube-piano-venv', '.piano-hifi-venv',
    'bin', 'build', 'coverage', 'data', 'dist', 'node_modules', 'output',
    'playwright-report', 'test-results', 'third-party', 'third_party', 'vendor'
]);
const EXCLUDED_PATH_PREFIXES = [
    'tools/Bookmark-Intel/',
    'tools/Local-MoE-Harness/',
    'tools/World-Book/tools/World-Portal/outer/orogen/',
    'tools/WatchFusion/voxelvision/',
    'tools/WatchFusion/nuvio/'
];

function countPhysicalLines(filePath) {
    const source = fs.readFileSync(filePath, 'utf8');
    if (!source) return 0;
    return source.replace(/\r?\n$/, '').split(/\r?\n/).length;
}

function isExcludedPath(filePath) {
    const normalized = path.relative(REPO_ROOT, filePath).split(path.sep).join('/');
    return EXCLUDED_PATH_PREFIXES.some((prefix) => normalized.startsWith(prefix));
}

function collectCodeFiles(directory, files = []) {
    fs.readdirSync(directory, { withFileTypes: true }).forEach((entry) => {
        const filePath = path.join(directory, entry.name);
        if (isExcludedPath(filePath)) return;
        if (entry.isDirectory()) {
            const name = entry.name.toLowerCase();
            if (!EXCLUDED_DIRECTORIES.has(name) && !name.endsWith('-venv') && !name.includes('venv')) {
                collectCodeFiles(filePath, files);
            }
            return;
        }
        if (CODE_EXTENSIONS.has(path.extname(entry.name).toLowerCase())) files.push(filePath);
    });
    return files;
}

function eligibleStagedPath(relative) {
    const normalized = relative.replace(/\\/g, '/');
    const parents = normalized.split('/').slice(0, -1);
    return CODE_EXTENSIONS.has(path.extname(normalized).toLowerCase())
        && !EXCLUDED_PATH_PREFIXES.some((prefix) => normalized.startsWith(prefix))
        && !parents.some((part) => {
            const name = part.toLowerCase();
            return EXCLUDED_DIRECTORIES.has(name)
                || name.endsWith('-venv') || name.includes('venv');
        });
}

if (process.argv.includes('--classify-snapshot-paths')) {
    const paths = JSON.parse(fs.readFileSync(0,'utf8'));
    if (!Array.isArray(paths) || paths.some(name => typeof name !== 'string') ||
        new Set(paths).size !== paths.length) throw new Error('Expected distinct Git paths');
    console.log(JSON.stringify({limit:MAX_LINES,headroom:HEADROOM_LINES,eligible:paths.filter(eligibleStagedPath)}));
    process.exit(0);
}

// A partially staged commit must be evaluated from Git's index, not from a
// possibly smaller working-tree version of the same file.
if (process.argv.includes('--staged')) {
    const { stagedFiles, physicalLines } = require('./first_party_staged_snapshot.js');
    const entries = stagedFiles(REPO_ROOT, eligibleStagedPath)
        .map(({ relative, source }) => ({ relative, lines: physicalLines(source) }));
    const violations = entries.filter((entry) => entry.lines > MAX_LINES);
    if (violations.length) {
        throw new Error('Staged first-party blobs exceed 450 lines:\n'
            + violations.map(({ relative, lines }) => `${lines} ${relative}`).join('\n'));
    }
    console.log('FIRST_PARTY_STAGED_SIZE_OK', JSON.stringify({ checked: entries.length }));
    process.exit(0);
}
const measured = collectCodeFiles(REPO_ROOT)
    .map((filePath) => ({
        filePath,
        relativePath: path.relative(REPO_ROOT, filePath),
        extension: path.extname(filePath).toLowerCase(),
        lines: countPhysicalLines(filePath)
    }))
    .sort((left, right) => right.lines - left.lines);
const oversized = measured.filter((entry) => entry.lines > MAX_LINES);

if (oversized.length) {
    const details = oversized.map((entry) => `${entry.lines} ${entry.relativePath}`).join('\n');
    throw new Error(`First-party code files exceed ${MAX_LINES} lines:\n${details}`);
}

// This is intentionally non-blocking. It gives Eve/Vera an early cleanup queue before a module
// crosses the hard 450-line boundary and starts blocking unrelated handoffs.
const nearLimit = measured.filter((entry) => entry.lines >= HEADROOM_LINES && entry.lines <= MAX_LINES);
if (nearLimit.length) {
    // Keep the full early-cleanup queue available explicitly without flooding every guardrail log.
    const visible = process.argv.includes('--verbose') ? nearLimit : nearLimit.slice(0, 8);
    console.warn('FIRST_PARTY_FILE_SIZE_HEADROOM', JSON.stringify({
        threshold: HEADROOM_LINES,
        maxLines: MAX_LINES,
        total: nearLimit.length,
        omitted: nearLimit.length - visible.length,
        files: visible.map(({ relativePath, lines }) => ({ relativePath, lines, remaining: MAX_LINES - lines }))
    }));
}

const byExtension = {};
let totalLines = 0;
for (const entry of measured) {
    totalLines += entry.lines;
    const bucket = byExtension[entry.extension] || { files: 0, lines: 0 };
    bucket.files += 1;
    bucket.lines += entry.lines;
    byExtension[entry.extension] = bucket;
}
const orderedByExtension = Object.fromEntries(
    Object.entries(byExtension).sort((left, right) => right[1].lines - left[1].lines)
);

console.log('FIRST_PARTY_FILE_SIZE_SMOKE_OK', JSON.stringify({
    maxLines: MAX_LINES,
    headroomLines: HEADROOM_LINES,
    nearLimitCount: nearLimit.length,
    measuredFiles: measured.length,
    totalLines,
    averageLines: measured.length ? Math.round((totalLines / measured.length) * 10) / 10 : 0,
    byExtension: orderedByExtension,
    largest: measured[0] || null
}));

// Keep the decomposition contracts reachable from the existing guardrail chain so these helpers
// cannot silently drift out of wiring after the oversized-file cleanup lands.
require('./structural_module_split_smoke.js');
