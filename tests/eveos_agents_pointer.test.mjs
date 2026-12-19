import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';

const root = process.cwd();
const pointerPath = path.join(root, 'AGENTS.md');
const canonicalRelative = 'docs/agents/AGENTS.md';
const canonicalPath = path.join(root, canonicalRelative);
const pointer = fs.readFileSync(pointerPath, 'utf8');
const canonical = fs.readFileSync(canonicalPath, 'utf8');

// This repository pointer uses a literal inline link. Its displayed label is not its destination.
const inlineLinks = text => [...text.matchAll(/\[([^\]\r\n]+)\]\(([^)\r\n]+)\)/g)];
const destinations = inlineLinks(pointer)
    .filter(([, label]) => label === canonicalRelative || label === `\`${canonicalRelative}\``)
    .map(([, , destination]) => destination);
assert.deepEqual(destinations, [canonicalRelative], 'root AGENTS pointer must link to the canonical rules file');
assert.match(pointer, /must read and follow/i, 'root pointer must preserve repository-wide instruction intent');
assert.ok(canonical.length > pointer.length * 10, 'canonical rules must contain the full rule set, not another pointer');
assert.match(canonical, /# EveOS Agent Rules/, 'canonical rules retain the EveOS rules heading');
assert.match(canonical, /## Architecture/, 'canonical rules retain architecture guidance');
assert.match(canonical, /## Branch hygiene and exact-state qualification/, 'canonical rules retain branch hygiene guidance');
assert.match(canonical, /## Browser Qualification & Verification/, 'canonical rules retain browser qualification guidance');

const providerPolicies = [
    ['visiting agent privacy and coordination rules', 'visiting-agent-privacy-and-coordination',
        '## Visiting agent privacy and coordination'],
    ['qualification policy', 'smoke-test-output-and-quota-policy',
        '## Smoke-test output and quota policy'],
];
const canonicalLines = canonical.split(/\r?\n/);
for (const [, , heading] of providerPolicies) {
    assert.equal(canonicalLines.filter(line => line === heading).length, 1,
        `canonical rules retain exactly one provider policy heading: ${heading}`);
}

for (const [file, identity] of [['CLAUDE.md', 'Iris (Claude Code)'], ['GEMINI.md', 'Astro (Gemini CLI)']]) {
    const provider = fs.readFileSync(path.join(root, file), 'utf8');
    assert.equal(provider.split(/\r?\n/, 1)[0], `# ${identity} — EveOS public workspace instructions`,
        `${file} must retain its own provider discovery identity`);
    const links = inlineLinks(provider);
    for (const [label, fragment] of providerPolicies) {
        const targets = links.filter(([, text]) => text === label).map(([, , destination]) => destination);
        assert.deepEqual(targets, [`${canonicalRelative}#${fragment}`],
            `${file} ${label} must link to its intended canonical policy heading`);
    }
}

console.log('EVEOS_AGENTS_POINTER_CONTRACT_OK canonical=docs/agents/AGENTS.md rootPointer=true providerPointers=2');
