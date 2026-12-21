'use strict';
// Offline parser only. Input source is never executed or included in the output.
const crypto = require('node:crypto');
const readline = require('node:readline');
const fs = require('node:fs');
const path = require('node:path');
const flow = require('./flow_sensor.cjs');
const {createCallableCollector,operationSites} = require('./js_callable_analysis.cjs');
const MIN = 30, MAX = 100000;
const PROTOCOL_TAG = /^(?:[a-z]+(?:_[a-z]+){2,}|[A-Z]+(?:_[A-Z]+){2,})$/;
const DEPRECATION = /^\s*\*?\s*(?:@deprecated\b|deprecated:\s+moved to [a-z_$][\w$]*(?:\.[a-z_$][\w$]*)+\s*\.?\s*$)/i;
const STORAGE_OPERATIONS = {
    web: new Set(['setItem','removeItem','clear']),
    core: new Set(['set','setItem','remove','removeItem','clear','clearAll','save','saveJson','saveText',
        'flush','flushOwnerPersistence','syncThemeBootConfig']),
    idb: new Set(['set','setIf','setPair','setGuarded','setPairIf','put','add','delete','remove','clear','clearIf'])
};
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
function nameOf(node) {
    if (!node) return '';
    if (node.type === 'Identifier') return node.name;
    if (node.type === 'Literal' && typeof node.value === 'string') return node.value;
    if (node.type === 'MemberExpression' && !node.computed) {
        const owner = nameOf(node.object), member = nameOf(node.property);
        return owner && member ? owner+'.'+member : '';
    }
    return '';
}
function forwardingBody(body) {
    let value = body;
    if (body.type==='BlockStatement') {
        if (body.body.length!==1 || body.body[0].type!=='ReturnStatement') return false;
        value = body.body[0].argument;
    }
    if (value?.type==='AwaitExpression') value=value.argument;
    if (value?.type==='ChainExpression') value=value.expression;
    return value?.type==='CallExpression';
}

function writtenOrderPreconditionLeads(tree) {
    // Bounded leads only: a witness outside these direct statements may establish presence.
    const assertions=new Set(['assert','assert.ok','requireContract','expect','check']);
    const member=(node,key)=>node?.type==='CallExpression'&&!node.optional&&node.arguments.length===1&&
        node.callee?.type==='MemberExpression'&&!node.callee.computed&&!node.callee.optional&&
        node.callee.object?.type==='Identifier'&&node.callee.property?.name===key&&
        node.arguments[0]?.type==='Literal'&&typeof node.arguments[0].value==='string'
        ?[node.callee.object.name,node.arguments[0].value]:null;
    const leads=[],pending=[tree];
    while(pending.length&&leads.length<24){
        const block=pending.pop();
        for(const [,node] of children(block))pending.push(node);
        if(!['Program','BlockStatement'].includes(block.type))continue;
        const present=new Set();
        for(const statement of block.body){
            const call=statement.type==='ExpressionStatement'?statement.expression:null;
            if(call?.type!=='CallExpression'||call.optional||!['Identifier','MemberExpression'].includes(call.callee.type)||!assertions.has(nameOf(call.callee))||!call.arguments[0]){
                present.clear();continue;
            }
            const conjuncts=[call.arguments[0]];
            while(conjuncts.length&&leads.length<24){
                const part=conjuncts.pop();
                if(part.type==='LogicalExpression'&&part.operator==='&&'){conjuncts.push(part.right,part.left);continue;}
                if(constraint(part,present))continue;
                if(part.type==='BinaryExpression'&&['<','>'].includes(part.operator)){
                    const [first,second]=part.operator==='<'?[part.left,part.right]:[part.right,part.left];
                    const a=member(first,'indexOf'),b=member(second,'indexOf');
                    if(a&&b&&a[0]===b[0]&&a[1]!==b[1]){
                        if(!present.has(JSON.stringify(a)))leads.push({line:part.loc.start.line,
                            scope:'DIRECT_LITERAL_INDEX_ORDER_PRECONDITION_LEAD',executionEstablished:false});
                        // A successful strict comparison of ordinary indices always implies the successor is present.
                        present.add(JSON.stringify(b));continue;
                    }
                }
                present.clear();
            }
        }
    }
    return leads.sort((a,b)=>a.line-b.line);
    function constraint(node,present){
        const value=member(node,'includes')??
            (node.type==='BinaryExpression'&&node.operator==='>='&&node.right.value===0?member(node.left,'indexOf'):null);
        if(!value)return false;
        present.add(JSON.stringify(value));return true;
    }
}

function writtenNodeChildLaunches(tree) {
    // One same-directory literal Node child, with no inferred invocation or outcome.
    const id=(n,s)=>n?.type==='Identifier' && n.name===s;
    const prop=(n,o,k)=>n?.type==='MemberExpression'&&!n.optional&&!n.computed&&id(n.object,o)&&id(n.property,k);
    const lit=n=>n?.type==='Literal'&&typeof n.value==='string' ? n.value : null;
    const vars=body=>body.flatMap(n=>n.type==='VariableDeclaration'&&n.kind==='const'?n.declarations:[]);
    const imported=(n,values)=>n?.type==='CallExpression'&&!n.optional&&id(n.callee,'require')
        &&n.arguments.length===1&&values.includes(lit(n.arguments[0]));
    const paths=vars(tree.body).filter(n=>id(n.id,'path')&&imported(n.init,['path','node:path']));
    const spawns=vars(tree.body).filter(n=>n.id.type==='ObjectPattern'&&n.id.properties.length===1
        &&n.id.properties[0].shorthand&&id(n.id.properties[0].key,'spawnSync')
        &&imported(n.init,['child_process','node:child_process']));
    if(paths.length!==1||spawns.length!==1)return [];
    const bindings=[];
    const pending=[tree];
    while(pending.length) {
        const n=pending.pop();
        if(n.type==='VariableDeclarator')bindings.push(n.id);
        if(['ImportSpecifier','ImportDefaultSpecifier','ImportNamespaceSpecifier'].includes(n.type))bindings.push(n.local);
        if(n.params)bindings.push(n.id,...n.params);
        if(n.type==='CatchClause')bindings.push(n.param);
        if(n.type==='ClassDeclaration'||n.type==='ClassExpression')bindings.push(n.id);
        if(n.type==='AssignmentExpression'||n.type==='UpdateExpression')bindings.push(n.left??n.argument);
        if(n.type==='UnaryExpression'&&n.operator==='delete')bindings.push(n.argument);
        if(n.type==='ForInStatement'||n.type==='ForOfStatement')bindings.push(n.left);
        pending.push(...children(n).map(([,x])=>x));
    }
    const names=n=>!n?[]:n.type==='Identifier'?[n.name]:
        n.type==='RestElement'?names(n.argument):n.type==='AssignmentPattern'?names(n.left):
        n.type==='ArrayPattern'?n.elements.flatMap(names):n.type==='ObjectPattern'?
            n.properties.flatMap(x=>names(x.type==='RestElement'?x.argument:x.value)):[nameOf(n)];
    const known=new Set(['path','spawnSync','require','__dirname','process','path.join','process.execPath']);
    if(bindings.some(n=>n!==paths[0].id&&n!==spawns[0].id&&names(n).some(x=>known.has(x))))return [];
    const out=[];
    for(const fn of tree.body.filter(x=>x.type==='FunctionDeclaration'&&x.params.length===0)) {
        if(bindings.some(n=>n!==fn.id&&names(n).includes(fn.id.name)))continue;
        const locals=vars(fn.body.body);
        for(const {init:call} of locals) {
            if(call?.type!=='CallExpression'||call.optional||!id(call.callee,'spawnSync')
                ||!prop(call.arguments[0],'process','execPath'))continue;
            const args=call.arguments[1];
            if(args?.type!=='ArrayExpression'||args.elements.length!==1||args.elements[0]?.type!=='Identifier')continue;
            const name=args.elements[0].name;
            const local=locals.filter(d=>id(d.id,name)&&d.start<call.start);
            if(out.length>=16||local.length!==1||bindings.some(n=>n!==local[0].id&&names(n).includes(name)))continue;
            const init=local[0].init;
            if(init?.type!=='CallExpression'||init.optional||!prop(init.callee,'path','join')||
                init.arguments.length!==2||!id(init.arguments[0],'__dirname'))continue;
            const leaf=lit(init.arguments[1]);
            if(leaf&&/^[A-Za-z0-9_][A-Za-z0-9_.-]{0,159}\.(?:js|cjs|mjs)$/.test(leaf))
                out.push({caller:fn.id.name,line:call.loc.start.line,leaf,scope:'DIRECT_WITHIN_FUNCTION_BODY'});
        }
    }
    return out;
}

function literalConsoleCall(node) {
    const call=node?.expression;
    return node?.type==='ExpressionStatement' && call?.type==='CallExpression' && !call.optional
        && ['console.log','console.warn'].includes(nameOf(call.callee))
        && call.arguments.every(arg => arg.type==='Literal' && typeof arg.value==='string');
}

function guardedOwnerRoute(body, name, params) {
    if (!/^[A-Za-z_$][\w$]*\.[A-Za-z_$][\w$]*$/.test(name)
        || body.type!=='BlockStatement' || params.some(param =>
            param.type!=='Identifier' && !(param.type==='AssignmentPattern' && param.left.type==='Identifier'))) return null;
    const offset=literalConsoleCall(body.body[0]) ? 1 : 0;
    const head=body.body[offset];
    const guard = head?.test, receiver = nameOf(guard?.left);
    const check = guard?.right;
    const arm = head?.consequent;
    const statement = arm?.type==='BlockStatement' && arm.body.length===1 ? arm.body[0] : arm;
    const call = statement?.argument;
    const target = nameOf(call?.callee);
    if (head?.type!=='IfStatement' || guard?.type!=='LogicalExpression' || guard.operator!=='&&'
        || check?.type!=='BinaryExpression' || check.operator!=='==='
        || check.left?.type!=='UnaryExpression' || check.left.operator!=='typeof'
        || check.right?.type!=='Literal' || check.right.value!=='function'
        || statement?.type!=='ReturnStatement' || call?.type!=='CallExpression' || call.optional
        || !/^[A-Za-z_$][\w$]*\.[A-Za-z_$][\w$]*$/.test(target)
        || nameOf(check.left.argument)!==target || receiver!=='window.'+target.split('.')[0]
        || target===name) return null;
    const names = params.map(param => (param.left || param).name);
    // Limit fallback shapes so local declarations or rebinding do not turn a guard
    // into misleading source evidence. Their contract is not evaluated here.
    const tails = [...body.body.slice(offset+1), ...(head.alternate ? [head.alternate] : [])];
    if (names.includes('window') || names.includes(target.split('.')[0])
        || tails.some(node => node.type!=='ReturnStatement' &&
            !(node.type==='ExpressionStatement' && node.expression.type==='CallExpression'))
        || call.arguments.length!==names.length || call.arguments.some((arg,i) =>
            arg.type!=='Identifier' || arg.name!==names[i])) return null;
    const boundedTail=!head.alternate && (tails.length===1 || tails.length===2 && literalConsoleCall(tails[0]));
    const fallbackValue=boundedTail && tails.at(-1)?.type==='ReturnStatement' ? tails.at(-1).argument : null;
    let fallback=null;
    if (fallbackValue?.type==='ArrayExpression' && fallbackValue.elements.length===0) fallback='empty-array';
    if (fallbackValue?.type==='CallExpression' && !fallbackValue.optional
        && /^([A-Za-z_$][\w$]*)\.[A-Za-z_$][\w$]*$/.test(nameOf(fallbackValue.callee))
        && nameOf(fallbackValue.callee)!==target
        && fallbackValue.arguments.length===names.length
        && fallbackValue.arguments.every((arg,i)=>arg.type==='Identifier' && arg.name===names[i])) fallback='distinct-call';
    return {target,line:head.loc.start.line,hasExplicitFallback:Boolean(tails.length),fallback};
}

const booleanLiteral = node => node?.type==='Literal' && typeof node.value==='boolean';
function predicateShape(node, depth = 0) {
    if (!node || depth>12) return false;
    if (booleanLiteral(node)) return true;
    if (node.type==='BinaryExpression') return ['===','!==','==','!=','<','<=','>','>=','in','instanceof'].includes(node.operator);
    if (node.type==='UnaryExpression') return node.operator==='!';
    if (node.type==='LogicalExpression' && ['&&','||'].includes(node.operator)) {
        return predicateShape(node.left,depth+1) && predicateShape(node.right,depth+1);
    }
    // A syntactically recognizable builtin is a discovery hint, not proof of runtime binding.
    return node.type==='CallExpression' && !node.optional && !node.callee.optional &&
        ['Number.isInteger','Number.isFinite','Number.isSafeInteger','Number.isNaN','Array.isArray'].includes(nameOf(node.callee));
}

function globalBooleanSignal(node) {
    let access,role,flag;
    if (node.type==='AssignmentExpression' && node.operator==='=' && predicateShape(node.right)) {
        [access,role,flag]=[node.left,'write',booleanLiteral(node.right) ? node.right.value : null];
    } else if (node.type==='BinaryExpression' && ['===','!=='].includes(node.operator)) {
        if (booleanLiteral(node.right)) [access,role,flag]=[node.left,'compare',node.right.value];
        else if (booleanLiteral(node.left)) [access,role,flag]=[node.right,'compare',node.left.value];
    }
    if (access?.type!=='MemberExpression' || access.object.type!=='Identifier' ||
        !['window','globalThis'].includes(access.object.name)) return null;
    const member = access.computed ? (access.property.type==='Literal' ? access.property.value : null) :
        (access.property.type==='Identifier' ? access.property.name : null);
    if (typeof member!=='string' || !/^[A-Za-z_$][\w$]{0,159}$/.test(member)) return null;
    return {key:digest(member),role,value:flag,operator:node.operator,line:node.loc.start.line,column:node.loc.start.column,
        ...(flag===null ? {predicateSha256:digest(stable(node.right))} : {})};
}

// Only closed wrappers are eligible for comparison. Runtime and consumer
// requirements are separate premises even when this exact shape is recognized.
function closedIndexRoot(tree) {
    if (tree.body.length!==1) return null;
    const fn=tree.body[0], [index,policy]=fn.params||[], body=fn.body?.body;
    if (fn.type!=='FunctionDeclaration' || fn.async || fn.generator || fn.params.length!==2 ||
        index?.type!=='Identifier' || policy?.type!=='Identifier' || index.name===policy.name ||
        [fn.id?.name,index.name,policy.name].some(n=>['Number','window','globalThis'].includes(n))) return null;
    const isIndex=n=>n?.type==='Identifier' && n.name===index.name;
    if (body.length===1 && body[0].type==='ExpressionStatement') {
        const node=body[0].expression, signal=globalBooleanSignal(node), term=node.right;
        if (signal?.role!=='write' || node.left.optional || term?.type!=='LogicalExpression' || term.operator!=='&&') return null;
        const guarded=term.left.type==='LogicalExpression' && term.left.operator==='&&';
        const lower=guarded ? term.left.right : term.left, upper=term.right, bound=upper.right;
        const integer=guarded ? term.left.left : null;
        if (guarded && (integer.type!=='CallExpression' || integer.optional || integer.callee.optional ||
            nameOf(integer.callee)!=='Number.isInteger' || integer.arguments.length!==1 || !isIndex(integer.arguments[0]))) return null;
        if (lower.type!=='BinaryExpression' || !['>','>='].includes(lower.operator) ||
            !isIndex(lower.left) || lower.right.type!=='Literal' || !Number.isSafeInteger(lower.right.value) ||
            Math.abs(lower.right.value)>1000000 ||
            upper.type!=='BinaryExpression' || !['<','<='].includes(upper.operator) || !isIndex(upper.left) ||
            bound?.type!=='MemberExpression' || bound.optional || bound.computed || bound.object.type!=='Identifier' ||
            bound.object.name!==policy.name || bound.property.type!=='Identifier') return null;
        return {node,shape:{kind:'integer-index-publisher',field:bound.property.name,upperInclusive:upper.operator==='<=',
            lower:{value:lower.right.value,inclusive:lower.operator==='>='},integerOnly:guarded,
            receiver:node.left.object.name}};
    }
    if (body.length===2 && body[0].type==='IfStatement' && body[1].type==='ReturnStatement') {
        const {test:node,consequent,alternate}=body[0], signal=globalBooleanSignal(node);
        const values=consequent.type==='BlockStatement' ? consequent.body : [consequent];
        if (signal?.role==='compare' && signal.operator==='===' && signal.value===true && !alternate &&
            values.length===1 && values[0].type==='ReturnStatement' && isIndex(values[0].argument) &&
            body[1].argument?.type==='Literal' && body[1].argument.value===null) {
            const access=booleanLiteral(node.right) ? node.left : node.right;
            return {node,shape:{kind:'integer-index-selected-by-flag',receiver:access.object.name}};
        }
    }
    return null;
}

function browserMutation(node, sourceUsesObjectStore) {
    let access;
    if (node.type==='CallExpression') access=node.callee;
    else if (node.type==='AssignmentExpression') access=node.left;
    else if (node.type==='UpdateExpression' || node.type==='UnaryExpression' && node.operator==='delete') access=node.argument;
    if (access?.type!=='MemberExpression') return null;
    const receiver = nameOf(access.object).replace(/^(?:window|globalThis)\./,'');
    const method = access.computed && access.property.type!=='Literal' ? '' : nameOf(access.property);
    const webStorage = receiver==='localStorage' || receiver==='sessionStorage';
    let family;
    if (node.type==='AssignmentExpression' || node.type==='UpdateExpression' || node.operator==='delete') {
        if (webStorage) return {family:receiver,operation:'property-write',dynamic:!method,
            keySha256:method ? digest(method) : null};
        return null;
    }
    if (node.type!=='CallExpression') return null;
    if (webStorage && (!method || STORAGE_OPERATIONS.web.has(method))) family=receiver;
    else if (['IDBStore','EveCoreStorage','coreStorage'].includes(receiver) &&
        (!method || STORAGE_OPERATIONS[receiver==='IDBStore' ? 'idb' : 'core'].has(method))) family=receiver;
    else if (receiver==='indexedDB' && (!method || method==='deleteDatabase')) family=receiver;
    else if (STORAGE_OPERATIONS.idb.has(method) && (sourceUsesObjectStore && /^(?:store|objectStore)$/.test(receiver) ||
        access.object.type==='CallExpression' && /(?:^|\.)objectStore$/.test(nameOf(access.object.callee)))) {
        family='object-store-candidate';
    }
    if (!family) return null;
    const key = node.arguments[0];
    const keySha256 = key?.type==='Literal' && typeof key.value==='string' ? digest(key.value) : null;
    return {family,operation:method||'computed-call',
        dynamic:!method || method!=='clear' && key?.type!=='Literal',keySha256};
}

// Advisory-only callable leads. This deliberately small lexical subset is not
// a scope resolver, purity proof, or safe-extraction contract. Explicit local
// receivers are retained in the shape; ambient built-ins remain unverified.
function analyze(parser, source, extension, inventory = false, operations = false) {
    if (!source.trim()) return { state: 'EMPTY_NOT_MEASURED', units: [] };
    try {
        const deprecationLines = new Set();
        const tree = flow.parse(parser,source,extension,inventory ? () => {
            deprecationLines.clear(); // Discard comment observations from a failed parse mode.
            return {onComment(_block,text,_start,_end,loc) {
                if (deprecationLines.size>=32) return;
                for (const [offset,line] of text.split(/\r\n|[\n\r\u2028\u2029]/).entries()) {
                    if (DEPRECATION.test(line)) deprecationLines.add(loc.line+offset);
                    if (deprecationLines.size>=32) break;
                }
            }};
        } : undefined);
        if (!tree) throw new Error('parse');
        size(tree);
        const units = [], symbols = [], stack = [{ node: tree, parent: null, key: '', enclosingDefinition: false, enclosingUnit: null }];
        const callable = inventory && !operations ? createCallableCollector({children,digest,stable,minimum:MIN},source) : null;
        const protocolTags = new Map(), storageWrites = [], globalBooleanSignals = [];
        const topLevelAssignments = inventory ? new Set(tree.body.filter(node =>
            node.type==='ExpressionStatement' && node.expression.type==='AssignmentExpression'
            && node.expression.operator==='=').map(node => node.expression)) : null;
        const closedIndex = inventory ? closedIndexRoot(tree) : null;
        const sourceUsesObjectStore = inventory && /\bobjectStore\s*\(/.test(source);
        let symbolsOmitted = 0, protocolTagsOmitted = false, storageWritesOmitted = 0, globalBooleanSignalsOmitted = 0;
        while (stack.length) {
            const { node, parent, key, enclosingDefinition, enclosingUnit } = stack.pop();
            if (inventory && !operations) {
                callable.note(node);
                const signal = globalBooleanSignal(node);
                if (signal && globalBooleanSignals.length<256) {
                    if (closedIndex?.node===node) signal.closedIndexShape=closedIndex.shape;
                    globalBooleanSignals.push(signal);
                }
                else if (signal) globalBooleanSignalsOmitted++;
                const mutation = browserMutation(node,sourceUsesObjectStore);
                if (mutation && storageWrites.length<256) {
                    storageWrites.push({...mutation,line:node.loc.start.line,column:node.loc.start.column});
                } else if (mutation) storageWritesOmitted++;
            }
            if (inventory && node.type === 'Literal' && typeof node.value === 'string' &&
                node.value.length <= 72 && PROTOCOL_TAG.test(node.value) && !protocolTags.has(node.value)) {
                if (protocolTags.size < 96) protocolTags.set(node.value, node.loc.start.line);
                else protocolTagsOmitted = true;
            }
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
            const name = nameOf(binding?.key || binding || node.id);
            if (inventory && name && (binding || node.type === 'ClassDeclaration')) {
                const topLevelMember = topLevelAssignments.has(parent) && functionType &&
                    /^[A-Za-z_$][\w$]*\.[A-Za-z_$][\w$]*$/.test(name);
                const ownerRoute = functionType && parent?.type==='AssignmentExpression' && parent.operator==='='
                    ? guardedOwnerRoute(node.body,name,node.params) : null;
                if (symbols.length < 256) symbols.push({name,kind:node.type,line:node.loc.start.line,
                    ...(functionType && forwardingBody(node.body) ? {forwarding:true} : {}),
                    ...(topLevelMember ? {topLevelMember} : {}), ...(ownerRoute ? {ownerRoute} : {})});
                else symbolsOmitted++;
            }
            let measured = enclosingDefinition, measurementUnitOrdinal=enclosingUnit;
            if (binding && !measured && !operations) {
                const count = size(node);
                if (count >= MIN) {
                    const unit = { ordinal: units.length, kind: node.type, startLine: node.loc.start.line,
                        endLine: node.loc.end.line, astNodes: count, fingerprint: digest(stable({ binding, node })) };
                    if (inventory && name) {
                        // Ignore only the outer declaration/binding name. Retain inner
                        // identifiers, member accesses, literals and parameter names.
                        const {id,...body} = node;
                        unit.bindingIndependentFingerprint = digest(stable({body,flavor:
                            parent.type==='Property'||parent.type==='MethodDefinition' ? parent.kind : parent.type}));
                        unit.symbol = name;
                    }
                    units.push(unit);
                    measurementUnitOrdinal=unit.ordinal;
                    measured = true;
                    if (!inventory) continue;
                }
            }
            if (callable && functionType) callable.collect(node,parent,key,binding,name,enclosingDefinition,measurementUnitOrdinal);
            const links = children(node);
            for (let i = links.length - 1; i >= 0; i--) stack.push({
                node:links[i][1],parent:node,key:links[i][0],enclosingDefinition:measured,enclosingUnit:measurementUnitOrdinal});
        }
        if (operations) return {...operationSites(tree,{children,nameOf,digest,stable,browserMutation,symbols}),symbols,deprecationLines:[...deprecationLines],symbolsOmitted};
        const result = { state: units.length ? 'MEASURED' : 'NO_ELIGIBLE_DEFINITIONS', units };
        if (inventory) {
            Object.assign(result,{...callable.finish(),symbols,symbolsOmitted,protocolTagsOmitted,storageWrites,storageWritesOmitted,
            deprecationLines:[...deprecationLines].sort((a,b)=>a-b),globalBooleanSignals,globalBooleanSignalsOmitted,
            protocolTags:[...protocolTags].map(([name,line])=>({name,line})),
            writtenNodeChildLaunches:source.includes('spawnSync')?writtenNodeChildLaunches(tree):[],
            writtenOrderPreconditionLeads:source.includes('.indexOf')?writtenOrderPreconditionLeads(tree):[],
            flow:flow.measure(parser,source,extension,true,tree)});
        }
        return result;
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
            const result = analyze(parser, row.source, row.extension, row.inventory === true || row.operations === true, row.operations === true);
            process.stdout.write(JSON.stringify(flow.bindResponse(row,line,result)) + '\n');
        } catch (_) { process.exitCode = 1; rl.close(); }
    });
}
if (require.main === module) main();
module.exports = { analyze };
