'use strict';
// Offline parser only. Input source is never executed or included in the output.
const crypto = require('node:crypto');
const readline = require('node:readline');
const fs = require('node:fs');
const path = require('node:path');
const MIN = 30, MAX = 100000;
const digest = x => crypto.createHash('sha256').update(x).digest('hex');
const strip = new Set(['start', 'end', 'loc', 'range']);
function stable(node) {
    return JSON.stringify(node, (key, value) => strip.has(key) ? undefined :
        typeof value === 'bigint' ? { bigint: value.toString() } : value);
}
function children(node) {
    const out = [];
    for (const [key, value] of Object.entries(node)) {
        if (strip.has(key)) continue;
        if (Array.isArray(value)) {
            for (const item of value) if (item && typeof item.type === 'string') out.push([key, item]);
        } else if (value && typeof value.type === 'string') out.push([key, value]);
    }
    return out;
}
function size(node) {
    const pending = [node]; let count = 0;
    while (pending.length) {
        if (++count > MAX) throw new Error('budget');
        for (const [, child] of children(pending.pop())) pending.push(child);
    }
    return count;
}
function analyze(parser, source, extension) {
    if (!source.trim()) return { state: 'EMPTY_NOT_MEASURED', units: [] };
    let tree;
    try {
        const opts = { ecmaVersion: 'latest', locations: true, allowHashBang: true };
        const modes = extension === '.mjs' ? ['module'] : extension === '.cjs' ? ['script'] : ['script', 'module'];
        for (const mode of modes) {
            try { tree = parser.parse(source, { ...opts, sourceType: mode }); break; } catch (_) { /* no source output */ }
        }
        if (!tree) throw new Error('parse');
        size(tree);
        const units = [], stack = [{ node: tree, parent: null, key: '' }];
        while (stack.length) {
            const { node, parent, key } = stack.pop();
            const functionType = ['FunctionDeclaration', 'FunctionExpression', 'ArrowFunctionExpression'].includes(node.type);
            let binding = null;
            if (functionType && parent) {
                if (node.type === 'FunctionDeclaration') binding = node.id || { defaultExport: true };
                else if (parent.type === 'VariableDeclarator' && key === 'init') binding = parent.id;
                else if (parent.type === 'AssignmentExpression' && key === 'right') binding = parent.left;
                else if (['Property', 'MethodDefinition'].includes(parent.type) && key === 'value') {
                    binding = { key: parent.key, kind: parent.kind, computed: parent.computed, static: parent.static };
                }
            }
            // Do not treat IIFE containers or anonymous callbacks as independent definitions.
            if (binding) {
                const count = size(node);
                if (count >= MIN) {
                    units.push({ ordinal: units.length, kind: node.type, startLine: node.loc.start.line,
                        endLine: node.loc.end.line, astNodes: count, fingerprint: digest(stable({ binding, node })) });
                    continue; // no nested double counting
                }
            }
            const links = children(node);
            for (let i = links.length - 1; i >= 0; i--) stack.push({ node: links[i][1], parent: node, key: links[i][0] });
        }
        return { state: units.length ? 'MEASURED' : 'NO_ELIGIBLE_DEFINITIONS', units };
    } catch (_) { return { state: 'PARSE_OR_BUDGET_UNAVAILABLE', units: [] }; }
}
function main() {
    const parserPath = path.resolve(process.argv[2]);
    const parserHash = digest(fs.readFileSync(parserPath));
    if (parserHash !== process.argv[3]) throw new Error('Parser integrity mismatch');
    const parser = require(parserPath);
    if (parser.version !== '8.15.0') throw new Error('Parser version mismatch');
    const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
    rl.on('line', line => {
        try {
            const row = JSON.parse(line);
            const result = analyze(parser, row.source, row.extension);
            process.stdout.write(JSON.stringify(result) + '\n');
        } catch (_) { process.exitCode = 1; rl.close(); }
    });
}
if (require.main === module) main();
module.exports = { analyze };
