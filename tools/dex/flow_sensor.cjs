'use strict';
// Parse only, never execute input. Statement sites, not removable code or LOC.
const crypto = require('node:crypto');
const fs = require('node:fs');
const readline = require('node:readline');
const path = require('node:path');
const MAX = 100000;
const TERMINATORS = new Set(['ReturnStatement','ThrowStatement','BreakStatement','ContinueStatement']);
const EXCLUDED = new Set(['BlockStatement','EmptyStatement','FunctionDeclaration','ClassDeclaration','VariableDeclaration','ImportDeclaration','ExportNamedDeclaration','ExportDefaultDeclaration','ExportAllDeclaration']);
const digest = b => crypto.createHash('sha256').update(b).digest('hex');
function measure(parser, source, extension) {
    let tree;
    try {
        const modes = extension === '.mjs' ? ['module'] : extension === '.cjs' ? ['script'] : ['script','module'];
        for (const mode of modes) {
            try { tree = parser.parse(source, {ecmaVersion:'latest',sourceType:mode,locations:true,allowHashBang:true}); break; }
            catch (_) { /* no raw source/error messages in diagnostics */ }
        }
        if (!tree) throw new Error('parse');
        const stack = [tree], witnesses = []; let nodes = 0, sites = 0;
        while (stack.length) {
            const node = stack.pop();
            if (++nodes > MAX) throw new Error('budget');
            const suite = ['Program','BlockStatement','StaticBlock'].includes(node.type) ? node.body : node.type === 'SwitchCase' ? node.consequent : null;
            if (suite) {
                let terminator = null;
                for (const stmt of suite) {
                    if (EXCLUDED.has(stmt.type) || stmt.directive) continue;
                    sites++;
                    if (terminator) witnesses.push({start:stmt.start,end:stmt.end,line:stmt.loc.start.line,kind:stmt.type,
                        terminatorLine:terminator.loc.start.line,terminatorKind:terminator.type});
                    else if (TERMINATORS.has(stmt.type)) terminator = stmt;
                }
            }
            for (const val of Object.values(node)) {
                if (Array.isArray(val)) { for (const item of val) if (item && typeof item.type === 'string') stack.push(item); }
                else if (val && typeof val.type === 'string') stack.push(val);
            }
        }
        witnesses.sort((a,b)=>a.start-b.start || a.end-b.end);
        return {state:sites?'MEASURED':'NO_ELIGIBLE_SITES',sites,witnesses};
    } catch (_) { return {state:'PARSE_OR_BUDGET_UNAVAILABLE',sites:0,witnesses:[]}; }
}
function main() {
    const parserPath = path.resolve(process.argv[2]);
    if (digest(fs.readFileSync(parserPath)) !== process.argv[3]) throw new Error('Parser integrity mismatch');
    const parser = require(parserPath);
    if (parser.version !== '8.15.0') throw new Error('Parser version mismatch');
    const rl = readline.createInterface({input:process.stdin,crlfDelay:Infinity});
    rl.on('line', line=>{
        try { const row=JSON.parse(line); process.stdout.write(JSON.stringify(measure(parser,row.source,row.extension))+'\n'); }
        catch (_) { process.exitCode=1; rl.close(); }
    });
}
if (require.main===module) main();
module.exports={measure};
