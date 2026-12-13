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
const destinations = [...pointer.matchAll(/\[([^\]\r\n]+)\]\(([^)\r\n]+)\)/g)]
    .filter(([, label]) => label === canonicalRelative || label === `\`${canonicalRelative}\``)
    .map(([, , destination]) => destination);
assert.deepEqual(destinations, [canonicalRelative], 'root AGENTS pointer must link to the canonical rules file');
assert.match(pointer, /must read and follow/i, 'root pointer must preserve repository-wide instruction intent');
assert.ok(canonical.length > pointer.length * 10, 'canonical rules must contain the full rule set, not another pointer');
assert.match(canonical, /# EveOS Agent Rules/, 'canonical rules retain the EveOS rules heading');
assert.match(canonical, /## Architecture/, 'canonical rules retain architecture guidance');
assert.match(canonical, /## Branch hygiene and exact-state qualification/, 'canonical rules retain branch hygiene guidance');
assert.match(canonical, /## Browser Qualification & Verification/, 'canonical rules retain browser qualification guidance');

console.log('EVEOS_AGENTS_POINTER_CONTRACT_OK canonical=docs/agents/AGENTS.md rootPointer=true');
