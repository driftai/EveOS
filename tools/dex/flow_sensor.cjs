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
function parse(parser, source, extension, commentOptions = () => ({})) {
    const modes = extension === '.mjs' ? ['module'] : extension === '.cjs' ? ['script'] : ['script','module'];
    for (const mode of modes) {
        try {
            return parser.parse(source, {...commentOptions(),ecmaVersion:'latest',sourceType:mode,locations:true,allowHashBang:true});
        } catch (_) { /* unsupported code stays unmeasured */ }
    }
    return null;
}
function immediateBranches(stmt) {
    const regions = stmt.type==='IfStatement' ? [stmt.consequent,stmt.alternate]
        : stmt.type==='TryStatement' ? [stmt.block,stmt.handler?.body,stmt.finalizer] : [];
    return regions.filter(Boolean).flatMap(region => region.type==='BlockStatement' ? region.body : [region])
        .filter(child => !EXCLUDED.has(child.type) && !child.directive)
        .map(child => [child.start,child.end]);
}

// Entry into these direct, evaluated children establishes that the statement
// began. In particular, a condition says nothing about an unselected branch.
const ENTRY_CHILDREN = new Map([
    ['IfStatement',['test']],['WhileStatement',['test']],['DoWhileStatement',['test']],['DoWhileStatement',['test']],
    ['ForStatement',['init','test','update']],['SwitchStatement',['discriminant']],
    ['ForOfStatement',['right']],['ForInStatement',['right']],
    ['ReturnStatement',['argument']],['ThrowStatement',['argument']],['ExpressionStatement',['expression']]
]);

// Engines can stop on the callee or member token instead of the outer
// await, return or assignment. Follow only explicitly evaluated children.
const EXPRESSION_CHILDREN = new Map([
    ['AwaitExpression',['argument']],['ChainExpression',['expression']],
    ['CallExpression',['callee']],['NewExpression',['callee']],
    ['MemberExpression',['object','property']],['AssignmentExpression',['left','right']],
    ['LogicalExpression',['left','right']],['ConditionalExpression',['test','consequent','alternate']],
    ['BinaryExpression',['left','right']],['UnaryExpression',['argument']],['UpdateExpression',['argument']],
    ['VariableDeclaration',['declarations']],['VariableDeclarator',['init']]
]);

function expressionPoints(stmt, source) {
    const points = new Map(), remaining = (ENTRY_CHILDREN.get(stmt.type) || []).map(key=>stmt[key]);
    while (remaining.length) {
        const node = remaining.pop();
        if (!node) continue;
        if (node.start!==stmt.start) points.set(node.start,[node.start,node.loc.start.line,node.loc.start.column]);
        if (node.type==='MemberExpression' && node.computed && source[node.object.end]==='[') {
            const start=node.object.end, {line,column}=node.object.loc.end;
            points.set(start,[start,line,column]);
        }
        for (const key of EXPRESSION_CHILDREN.get(node.type) || []) {
            const child = node[key];
            if (Array.isArray(child)) remaining.push(...child);
            else remaining.push(child);
        }
    }
    return [...points.values()].sort((a,b)=>a[0]-b[0]);
}

function measure(parser, source, extension, includeUnits = false, parsed = null) {
    try {
        const tree = parsed || parse(parser,source,extension);
        if (!tree) throw new Error('parse');
        const stack = [tree], witnesses = [], units = [], entries = new Map(); let nodes = 0, sites = 0;
        while (stack.length) {
            const node = stack.pop();
            if (++nodes > MAX) throw new Error('budget');
            if (includeUnits && ['FunctionDeclaration','FunctionExpression','ArrowFunctionExpression'].includes(node.type)
                && !node.generator && node.body.type==='BlockStatement'
                && node.params.every(param=>param.type==='Identifier')) {
                const first = node.body.body.find(statement=>!statement.directive);
                if (first) entries.set(first,[node.start,node.end]);
            }
            const suite = ['Program','BlockStatement','StaticBlock'].includes(node.type) ? node.body : node.type === 'SwitchCase' ? node.consequent : null;
            if (suite) {
                let terminator = null;
                for (const stmt of suite) {
                    if (EXCLUDED.has(stmt.type) || stmt.directive) continue;
                    sites++;
                    if (includeUnits || terminator) {
                        const position = {start:stmt.start,end:stmt.end,line:stmt.loc.start.line,kind:stmt.type};
                        if (includeUnits) {
                            position.column = stmt.loc.start.column;
                            const expressions = expressionPoints(stmt,source);
                            if (expressions.length) position.entryExpressions = expressions;
                        }
                        if (entries.has(stmt)) position.entryFunction = entries.get(stmt);
                        const branches = includeUnits ? immediateBranches(stmt) : [];
                        if (branches.length) position.immediateBranches = branches;
                        if (includeUnits) units.push(position);
                        if (terminator) witnesses.push({...position,
                            terminatorLine:terminator.loc.start.line,terminatorKind:terminator.type});
                    }
                    if (!terminator && TERMINATORS.has(stmt.type)) terminator = stmt;
                }
            }
            for (const val of Object.values(node)) {
                if (Array.isArray(val)) { for (const item of val) if (item && typeof item.type === 'string') stack.push(item); }
                else if (val && typeof val.type === 'string') stack.push(val);
            }
        }
        const sourceOrder = (a,b) => a.start-b.start || a.end-b.end;
        const result = {state:sites?'MEASURED':'NO_ELIGIBLE_SITES',sites,witnesses:witnesses.sort(sourceOrder)};
        if (includeUnits) result.units = units.sort(sourceOrder);
        return result;
    } catch (_) { return {state:'PARSE_OR_BUDGET_UNAVAILABLE',sites:0,witnesses:[]}; }
}
function commentRoles(parser, source, extension, spans) {
    if (!['.js','.mjs','.cjs'].includes(extension) || typeof source!=='string' ||
        Buffer.byteLength(source)>262144 || !Array.isArray(spans) || spans.length>100) return null;
    const comments = [], starts = [0], lines = source.split('\n');
    for (const line of lines) starts.push(starts.at(-1)+line.length+1);
    if (!parse(parser,source,extension,()=>{comments.length=0;return {
        onComment(_block,_text,start,end){if (source.slice(start,start+2)!=='#!') comments.push([start,end]);}
    };})) return null;
    return spans.map(([line,start,end]) => {
        if (![line,start,end].every(Number.isSafeInteger) || line<1 || line>lines.length ||
            start<0 || end<=start || end>lines[line-1].length) return 'UNKNOWN';
        const offset=starts[line-1];
        return comments.some(([a,b])=>a<=offset+start && b>=offset+end) ? 'PARSED_COMMENT_ONLY' : 'UNKNOWN';
    });
}
function bindResponse(row, line, result) {
    return typeof row.boundSourcePath === 'string' && row.boundSourcePath.length > 0
        ? {requestSha256:digest(line),result} : result;
}
function main() {
    const parserPath = path.resolve(process.argv[2]);
    if (digest(fs.readFileSync(parserPath)) !== process.argv[3]) throw new Error('Parser integrity mismatch');
    const parser = require(parserPath);
    if (parser.version !== '8.15.0') throw new Error('Parser version mismatch');
    const rl = readline.createInterface({input:process.stdin,crlfDelay:Infinity});
    rl.on('line', line=>{
        try { const row=JSON.parse(line); const result=Object.hasOwn(row,'commentSpans')
            ? commentRoles(parser,row.source,row.extension,row.commentSpans)
            : measure(parser,row.source,row.extension,row.includeUnits === true);
            process.stdout.write(JSON.stringify(bindResponse(row,line,result))+'\n'); }
        catch (_) { process.exitCode=1; rl.close(); }
    });
}
if (require.main===module) main();
module.exports={measure,parse,bindResponse};
