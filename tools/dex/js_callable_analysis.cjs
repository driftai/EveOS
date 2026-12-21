'use strict';
// Callable inventory only: consume nodes from the existing parser and traversal.
function createCallableCollector({children,digest,stable,minimum:MIN}, source) {
    const CALLABLE_CAP = 128, CALLABLE_ATTEMPTS = 256, CALLABLE_NODES = 512;
    const CALLABLE_AMBIENT = new Set(['String','Set','Boolean']);
    const CALLABLE_CLASS = 'LOCAL_SYNTAX_UNVERIFIED_AMBIENT';
    function callableBinding(node,parent,key,binding,name) {
        if (!binding || !name || node.async || node.generator || node.body?.type!=='BlockStatement') return null;
        if (node.type==='FunctionDeclaration' && node.id?.type==='Identifier') return 'declaration';
        if (parent.type==='VariableDeclarator' && key==='init' && parent.id.type==='Identifier') return 'variable-initializer';
        if (parent.type==='AssignmentExpression' && key==='right' && parent.operator==='=' &&
            (parent.left.type==='Identifier' || (parent.left.type==='MemberExpression' &&
            !parent.left.computed && /^[A-Za-z_$][\w$]*(?:\.[A-Za-z_$][\w$]*)+$/.test(name)))) return 'assignment';
        return null;
    }
    function noteCallableAmbient(node,shadowed) {
        // File-wide conservatism: even a binding in an unrelated scope withholds
        // ambient-dependent leads. Destructuring and imports are not overlooked.
        const patterns=[];
        if (node.type==='VariableDeclarator') patterns.push(node.id);
        if (['FunctionDeclaration','FunctionExpression','ArrowFunctionExpression'].includes(node.type))
            patterns.push(node.id,...node.params);
        if (['ClassDeclaration','ClassExpression'].includes(node.type)) patterns.push(node.id);
        if (node.type==='CatchClause') patterns.push(node.param);
        if (['ImportSpecifier','ImportDefaultSpecifier','ImportNamespaceSpecifier'].includes(node.type)) patterns.push(node.local);
        if (node.type==='AssignmentExpression') patterns.push(node.left);
        if (node.type==='UpdateExpression') patterns.push(node.argument);
        for (const pattern of patterns) {
            const pending=pattern?[pattern]:[];
            while (pending.length) {
                const p=pending.pop();
                if (p.type==='Identifier' && CALLABLE_AMBIENT.has(p.name)) shadowed.add(p.name);
                else if (p.type==='RestElement') pending.push(p.argument);
                else if (p.type==='AssignmentPattern') pending.push(p.left);
                else if (p.type==='ArrayPattern') pending.push(...p.elements.filter(Boolean));
                else if (p.type==='ObjectPattern') pending.push(...p.properties.map(x=>x.type==='RestElement'?x.argument:x.value));
                else if (p.type==='MemberExpression' && p.object.type==='Identifier' &&
                    ['globalThis','window','global','self'].includes(p.object.name)) {
                    const member=p.computed?p.property.value:p.property.name;
                    if (CALLABLE_AMBIENT.has(member)) shadowed.add(member);
                    else if (p.computed && typeof member!=='string') for (const n of CALLABLE_AMBIENT) shadowed.add(n);
                }
            }
        }
    }
    function callableShape(node,shadowed) {
        const ambient=new Set();
        let remaining=CALLABLE_NODES;
        const visit=()=>--remaining>=0;
        function params(list,scope) {
            for (const p of list) {
                if (!visit() || p.type!=='Identifier' || p.name==='arguments' || scope.has(p.name)) return false;
                scope.add(p.name);
            }
            return true;
        }
        function expr(n,scope) {
            if (!n || !visit()) return false;
            switch(n.type) {
            case 'Literal': return !n.regex && typeof n.value!=='bigint';
            case 'Identifier':
                if (n.name==='arguments'||n.name==='eval') return false;
                if (scope.has(n.name)) return true;
                if (CALLABLE_AMBIENT.has(n.name)&&!shadowed.has(n.name)) {ambient.add(n.name);return true;}
                return false;
            case 'ArrayExpression': return n.elements.every(x=>x&&expr(x,scope));
            case 'MemberExpression': return !n.optional&&expr(n.object,scope)&&
                (n.computed?expr(n.property,scope):n.property.type==='Identifier');
            case 'CallExpression': case 'NewExpression': return !n.optional&&expr(n.callee,scope)&&n.arguments.every(x=>expr(x,scope));
            case 'UnaryExpression': return n.operator!=='delete'&&expr(n.argument,scope);
            case 'BinaryExpression': case 'LogicalExpression': return expr(n.left,scope)&&expr(n.right,scope);
            case 'ConditionalExpression': return expr(n.test,scope)&&expr(n.consequent,scope)&&expr(n.alternate,scope);
            case 'ArrowFunctionExpression': {
                if (n.async) return false;
                const own=new Set();if(!params(n.params,own)) return false;
                const local=new Set([...scope,...own]);
                return n.body.type==='BlockStatement'?block(n.body,local):expr(n.body,local);
            }
            default: return false;
            }
        }
        function stmt(n,scope) {
            if (!n || !visit()) return false;
            switch(n.type) {
            case 'BlockStatement': return block(n,scope);
            case 'ReturnStatement': return !n.argument||expr(n.argument,scope);
            case 'ExpressionStatement': return !n.directive&&expr(n.expression,scope);
            case 'IfStatement': return expr(n.test,scope)&&stmt(n.consequent,new Set(scope))&&
                (!n.alternate||stmt(n.alternate,new Set(scope)));
            case 'EmptyStatement': return true;
            default: return false;
            }
        }
        function block(n,outer) {
            if (!visit()) return false;
            const scope=new Set(outer), declared=new Set();
            // Withhold ambiguous shadowing/TDZ cases rather than resolve them.
            for (const s of n.body) if (s.type==='VariableDeclaration') {
                if (s.kind!=='const' || s.declarations.some(d=>d.id.type!=='Identifier'||
                    d.id.name==='arguments'||scope.has(d.id.name)||declared.has(d.id.name)||CALLABLE_AMBIENT.has(d.id.name))) return false;
                for (const d of s.declarations) declared.add(d.id.name);
            }
            for (const s of n.body) {
                if (s.type==='VariableDeclaration') {
                    if (!visit()) return false;
                    for (const d of s.declarations) {
                        if (!visit()||!d.init||!expr(d.init,scope)) return false;
                        scope.add(d.id.name);
                    }
                } else if (!stmt(s,scope)) return false;
            }
            return true;
        }
        const scope=new Set();
        if (!params(node.params,scope)||!block(node.body,scope)) return null;
        return {safeClass:CALLABLE_CLASS,ambientNames:[...ambient].sort(),
            shapeFingerprint:digest(stable({family:node.type==='ArrowFunctionExpression'?'arrow':'ordinary',params:node.params,body:node.body}))};
    }
    function callableLeads(pending,shadowed,dynamic,source,omissions) {
        const leads=[];
        for (const item of pending) {
            const {node,name,form,coveredByMeasuredDefinition,measurementUnitOrdinal}=item;
            if (dynamic || !form) {omissions.unsupported++;continue;}
            // Size bound before stable serialization and lexical classification.
            const work=[node];let count=0;
            while (work.length && ++count<=CALLABLE_NODES) for(const [,c] of children(work.pop())) work.push(c);
            if (count>CALLABLE_NODES) {omissions.oversized++;continue;}
            if (count<MIN) {omissions.belowMinimum++;continue;}
            const shape=callableShape(node,shadowed);
            if (!shape) {omissions.unsafeOrUnsupported++;continue;}
            if (leads.length>=CALLABLE_CAP) {omissions.retentionCap++;continue;}
            leads.push({...shape,ordinal:leads.length,symbol:name,bindingForm:form,kind:node.type,
                coveredByMeasuredDefinition,measurementUnitOrdinal,astNodes:count,
                startOffset:node.start,endOffset:node.end,startLine:node.loc.start.line,startColumn:node.loc.start.column,
                endLine:node.loc.end.line,endColumn:node.loc.end.column,
                occurrenceSha256:digest(source.slice(node.start,node.end))});
        }
        return leads;
    }

    const callablePending=[], callableShadowed=new Set();
    const callableOmissions={attemptCap:0,unsupported:0,oversized:0,belowMinimum:0,unsafeOrUnsupported:0,retentionCap:0};
    let callableDynamic=false, callableUnavailable=false;
    function note(node) {
        try { noteCallableAmbient(node,callableShadowed); } catch (_) { callableUnavailable=true; }
        if (node.type==='WithStatement'||(node.type==='CallExpression'&&node.callee.type==='Identifier'&&node.callee.name==='eval')) callableDynamic=true;
    }
    function collect(node,parent,key,binding,name,enclosingDefinition,measurementUnitOrdinal) {
        if (binding && name) {
            if (callablePending.length<CALLABLE_ATTEMPTS) callablePending.push({node,name,
                form:callableBinding(node,parent,key,binding,name),coveredByMeasuredDefinition:enclosingDefinition,
                measurementUnitOrdinal});
            else callableOmissions.attemptCap++;
        }
    }
    function finish() {
        let leads=[];
        if (!callableUnavailable) {
            try { leads=callableLeads(callablePending,callableShadowed,callableDynamic,source,callableOmissions); }
            catch (_) { callableUnavailable=true; }
        }
        if (callableUnavailable) {
            for (const reason of Object.keys(callableOmissions)) if (reason!=='attemptCap') callableOmissions[reason]=0;
            callableOmissions.analysisUnavailable=callablePending.length;
        }
        return {nestedCallableLeads:leads,nestedCallableState:callableUnavailable?'ANALYSIS_UNAVAILABLE':'BOUNDED',nestedCallableOmissions:callableOmissions};
    }
    return {note,collect,finish};
}

// A named, single-result calculation can be written as an arrow or a return.
// Preserve operand order, arity, property names, ambient bindings and literals.
// Never substitute through a nested scope or treat a property name as a parameter.
function returnPattern(node, parent, digest, stable) {
    if (node.async || node.generator || !node.params.length || node.params.length > 8 ||
        (!node.id && !['VariableDeclarator','AssignmentExpression','Property'].includes(parent?.type))) return null;
    const params = node.params.map(p => p.type === 'Identifier' ? p.name : null);
    if (params.includes(null) || new Set(params).size !== params.length) return null;
    let expression = node.body;
    if (expression.type === 'BlockStatement') {
        if (expression.body.length !== 1 || expression.body[0].type !== 'ReturnStatement') return null;
        expression = expression.body[0].argument;
    }
    let count = 0, referenced = false;
    function encode(n) {
        if (!n || ++count > 96 || n.optional) throw new RangeError();
        switch (n.type) {
        case 'Identifier': {
            const index = params.indexOf(n.name);
            if (index === -1) return ['ambient', n.name];
            referenced = true;
            return ['arg', index];
        }
        case 'Literal': return ['literal', n];
        case 'MemberExpression':
            if (n.computed) return ['index', encode(n.object), encode(n.property)];
            if (n.property.type === 'Identifier') return ['member', encode(n.object), n.property.name];
            break;
        case 'CallExpression': return ['call', encode(n.callee), n.arguments.map(encode)];
        case 'UnaryExpression':
            if (n.operator !== 'delete') return ['unary', n.operator, encode(n.argument)];
            break;
        case 'BinaryExpression': case 'LogicalExpression': return [n.operator, encode(n.left), encode(n.right)];
        case 'ConditionalExpression': return ['conditional', encode(n.test), encode(n.consequent), encode(n.alternate)];
        }
        throw new RangeError();
    }
    try {
        const result = encode(expression);
        return referenced && count >= 6 ? digest(stable([params.length, result])) : null;
    } catch (err) {
        if (err instanceof RangeError) return null;
        throw err;
    }
}

function clampShape(call, nameOf) {
    const outer = nameOf(call.callee);
    if (!['Math.max','Math.min'].includes(outer) || call.arguments.length !== 2) return null;
    const split = args => {
        const index = args.findIndex(a => a.type === 'Literal' && Number.isFinite(a.value));
        return index < 0 ? [] : [args[index].value, args[1-index]];
    };
    const [first, inner] = split(call.arguments);
    const lowerFirst = outer === 'Math.max';
    if (inner?.type !== 'CallExpression' || inner.arguments.length !== 2 ||
        nameOf(inner.callee) !== (lowerFirst ? 'Math.min' : 'Math.max')) return null;
    const [second, value] = split(inner.arguments);
    const bounds = lowerFirst ? [first, second] : [second, first];
    if (!value || ['Literal','SpreadElement'].includes(value.type) || bounds[0] >= bounds[1]) return null;
    const input = [];
    let term = value;
    for (let i=0; i<4; i++) {
        if (term.type === 'LogicalExpression') {
            input.push(term.operator);
            term = term.left;
        } else if (term.type === 'CallExpression' && nameOf(term.callee) === 'Number' && term.arguments.length === 1) {
            input.push('Number');
            term = term.arguments[0];
        } else break;
    }
    return {operation:'numeric-clamp', bounds, input, operand:nameOf(term)};
}

// Keep context local to the actual statement sequence. A guard elsewhere in the
// file, a nested conditional or a different delegate is not fallback evidence.
function blockHints(block, nameOf, hints) {
    let delegate, stopped;
    for (const stmt of block.body) {
        const expr = stmt.expression;
        if (stmt.type === 'IfStatement' && !stmt.alternate) {
            const test = stmt.test.type === 'ChainExpression' ? stmt.test.expression : stmt.test;
            const body = stmt.consequent.body;
            const target = nameOf(test);
            if (test.type === 'MemberExpression' && /^window\.[\w$]+\.[\w$]+$/.test(target) &&
                Array.isArray(body) && body.length === 2 && body[0].expression?.type === 'CallExpression' &&
                nameOf(body[0].expression.callee) === target && body[1].type === 'ReturnStatement') {
                delegate = {target, line:stmt.loc.start.line};
            }
        }
        const handler = expr?.type === 'AssignmentExpression' && expr.operator === '=' &&
            nameOf(expr.left).endsWith('.onclick') &&
            ['FunctionExpression','ArrowFunctionExpression'].includes(expr.right.type);
        const next = {};
        if (handler && delegate) next.delegate = delegate;
        if (stopped) next.stopLine = stopped;
        if (Object.keys(next).length) hints.set(stmt,next);
        if (expr?.type === 'CallExpression' && /\.(stopPropagation|stopImmediatePropagation)$/.test(nameOf(expr.callee)))
            stopped = stmt.loc.start.line;
    }
}

function flagEncoding(value) {
    const values = value?.type === 'ConditionalExpression' ? [value.consequent,value.alternate] : [value];
    if (values.every(v=>v?.type === 'Literal' && ['1','0'].includes(v.value))) return 'digit-string';
    if (values.every(v=>v?.type === 'Literal' && ['true','false'].includes(v.value))) return 'boolean-string';
    return null;
}

function namespaceUse(node, parent, nameOf) {
    if (node.type !== 'MemberExpression' || parent?.type === 'AssignmentExpression' && parent.left === node) return;
    const owner = nameOf(node.object).replace(/^(window|globalThis)\./,'');
    if (!/^[A-Za-z_$][\w$]*$/.test(owner) || ['window','globalThis'].includes(owner)) return;
    const member = node.computed ? (node.property.type === 'Literal' ? node.property.value : null) : node.property.name;
    if (member !== null && (typeof member !== 'string' || !/^[A-Za-z_$][\w$]*$/.test(member))) return;
    const kind = member === null ? 'dynamic' :
        parent?.type === 'CallExpression' && parent.callee === node ? 'call' : 'reference';
    return [owner+'.'+(member ?? '*'),kind,node.loc.start.line,node.loc.start.column];
}

function publishedMembers(node,nameOf) {
    if (node.type !== 'AssignmentExpression' || node.operator !== '=') return [];
    const name = nameOf(node.left);
    if (!/^(window|globalThis)\.[\w$]+$/.test(name)) return [];
    const owner = name.split('.')[1];
    if (node.right.type === 'Identifier' && node.right.name === owner) return [owner];
    if (node.right.type !== 'ObjectExpression') return [];
    return node.right.properties.filter(p=>p.type === 'Property' && !p.computed && p.kind === 'init' &&
        ['Identifier','ArrowFunctionExpression','FunctionExpression'].includes(p.value.type))
        .map(p=>name+'.'+nameOf(p.key));
}

function describeFallback(node,route,nameOf) {
    if (!route || node.body.type !== 'BlockStatement') return;
    const last = node.body.body.at(-1);
    const value = last?.argument;
    let behavior = route.fallback || (route.hasExplicitFallback ? 'unresolved' : 'implicit-undefined');
    if (last?.type === 'ReturnStatement' && value?.type === 'LogicalExpression' && value.operator === '||' &&
        value.left.type === 'Identifier' && node.params.some(p=>p.type==='Identifier' && p.name===value.left.name) &&
        value.right.type === 'Literal' && value.right.value === '') behavior = 'argument-or-empty-string';
    if (last?.expression?.type === 'CallExpression' && ['console.warn','console.error'].includes(nameOf(last.expression.callee)))
        behavior = 'diagnostic-then-undefined';
    route.fallbackBehavior = behavior;
}

function operationSites(tree, {children,nameOf,digest,stable,browserMutation,symbols}) {
    const hints = new WeakMap(), uses = [], published = new Set();
    const routes = new Map(symbols.filter(s=>s.ownerRoute).map(s=>[s.line,s]));
    let omittedUses = 0;
    const sites = [], stack = [[tree,null]];
    let omitted = 0;
    function add(node, facts) {
        if (sites.length >= 128) { omitted++; return; }
        sites.push({...facts,line:node.loc.start.line,column:node.loc.start.column});
    }
    while (stack.length) {
        const [node,parent,context,params] = stack.pop();
        if (node.type === 'BlockStatement') blockHints(node, nameOf, hints);
        const use = namespaceUse(node,parent,nameOf);
        if (use) {
            if (uses.length < 2048) uses.push(use);
            else omittedUses++;
        }
        for (const member of publishedMembers(node,nameOf)) published.add(member);
        let local = hints.has(node) ? {...context,...hints.get(node)} : context;
        if (/Function/.test(node.type))
            local = parent?.type === 'AssignmentExpression' && local?.delegate ? {delegate:local.delegate} : undefined;
        const slots = /Function/.test(node.type) ? node.params.map(p=>p.type==='Identifier' ? p.name : null) : params;
        for (const [, child] of children(node).reverse()) stack.push([child,node,local,slots]);
        if (['FunctionDeclaration','ArrowFunctionExpression','FunctionExpression'].includes(node.type)) {
            const symbol = routes.get(node.loc.start.line);
            if (symbol && parent?.type === 'AssignmentExpression' && symbol.name === nameOf(parent.left))
                describeFallback(node,symbol.ownerRoute,nameOf);
            const signature = returnPattern(node, parent, digest, stable);
            if (signature) add(node,{operation:'parameterized-return',signature});
        }
        if (node.type !== 'CallExpression') continue;
        const clamp = clampShape(node,nameOf);
        if (clamp) {
            const slot = params?.indexOf(clamp.operand.split('.')[0]) ?? -1;
            const effect = parent?.type === 'AssignmentExpression' && parent.left.type === 'MemberExpression'
                ? 'member-write' : parent?.type === 'ReturnStatement' || parent?.type === 'ArrowFunctionExpression'
                ? 'return' : parent?.type === 'VariableDeclarator' ? 'binding' :
                    parent?.type === 'CallExpression' ? 'call-argument' : 'nested';
            add(node,{...clamp, parameterSlots:slot < 0 ? [] : [slot],effect});
        }
        const mutation = browserMutation(node,false);
        if (mutation && ['localStorage','sessionStorage'].includes(mutation.family) && mutation.operation !== 'computed-call') {
            const data = node.arguments[1];
            const json = mutation.operation === 'setItem' && data?.type === 'CallExpression' &&
                nameOf(data.callee) === 'JSON.stringify';
            add(node,{...mutation,...local,flagEncoding:flagEncoding(data),operation:json ? 'write-json' : mutation.operation});
        }
        if (nameOf(node.callee) !== 'JSON.parse') continue;
        const arg = node.arguments[0];
        const read = arg?.type === 'LogicalExpression' && ['||','??'].includes(arg.operator) ? arg.left : arg;
        if (read?.type !== 'CallExpression') continue;
        const family = nameOf(read.callee).replace(/^(window|globalThis)\./,'');
        if (!['localStorage.getItem','sessionStorage.getItem'].includes(family)) continue;
        const key = read.arguments[0];
        add(node,{operation:'read-json',family:family.split('.')[0],fallback:read===arg ? null : arg.operator,
            keySha256:key?.type==='Literal' && typeof key.value==='string' ? digest(key.value) : null});
    }
    return {state:'PARSED', sites, omitted, uses, published:[...published], omittedUses};
}

module.exports = {createCallableCollector,operationSites};
