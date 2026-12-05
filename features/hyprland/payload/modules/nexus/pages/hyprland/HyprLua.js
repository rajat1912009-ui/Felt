.pragma library

// HyprLua is a static Lua reader/editor helper. It deliberately never evaluates
// user configuration: evaluating arbitrary files from ~/.config would execute
// user code merely because a Nexus page was opened.
//
// Supported read shapes:
//   - top-level `return { key = literalOrExpression, ... }` tables for variables;
//   - `bind(...)`, `hl.bind(...)`, and static `create_bind(...)` call sites;
//   - scalar/array variables, local aliases, numeric loops, and literal ipairs loops.
//
// Dynamic expressions that cannot be resolved are counted and surfaced in the
// page. The reader never evaluates Lua or silently invents shortcut values.

function tokenize(source) {
    // Each token keeps source offsets so edits can replace only a value or a
    // Uriel-owned block instead of reserialising the user's entire Lua file.
    const tokens = [];
    let i = 0;
    let line = 1;

    const push = (kind, value, start, end, tokenLine) => {
        tokens.push({ kind, value, start, end, line: tokenLine, raw: source.slice(start, end) });
    };

    // Lua long strings/comments use [=[ ... ]=] with any number of '=' signs.
    // Supporting the delimiter level avoids truncating comments containing ]].
    function longBracketAt(offset) {
        const match = source.slice(offset).match(/^\[(=*)\[/);
        return match ? { equals: match[1], length: match[0].length } : null;
    }

    while (i < source.length) {
        const ch = source[i];

        if (ch === '\n') { line++; i++; continue; }
        if (/\s/.test(ch)) { i++; continue; }

        if (ch === '-' && source[i + 1] === '-') {
            i += 2;
            const long = longBracketAt(i);
            if (long) {
                i += long.length;
                const close = ']' + long.equals + ']';
                const end = source.indexOf(close, i);
                const stop = end < 0 ? source.length : end + close.length;
                for (; i < stop; i++) if (source[i] === '\n') line++;
            } else {
                while (i < source.length && source[i] !== '\n') i++;
            }
            continue;
        }

        if (ch === '"' || ch === "'") {
            const start = i;
            const tokenLine = line;
            const quote = ch;
            i++;
            let value = '';
            while (i < source.length) {
                const current = source[i++];
                if (current === quote) break;
                if (current === '\n') line++;
                if (current === '\\' && i < source.length) {
                    const escaped = source[i++];
                    const map = { a: '\x07', b: '\b', f: '\f', n: '\n', r: '\r', t: '\t', v: '\x0b', '\\': '\\', '"': '"', "'": "'" };
                    value += map[escaped] !== undefined ? map[escaped] : escaped;
                } else {
                    value += current;
                }
            }
            push('string', value, start, i, tokenLine);
            continue;
        }

        const long = ch === '[' ? longBracketAt(i) : null;
        if (long) {
            const start = i;
            const tokenLine = line;
            i += long.length;
            const close = ']' + long.equals + ']';
            const end = source.indexOf(close, i);
            if (end < 0) break;
            const value = source.slice(i, end);
            const stop = end + close.length;
            for (; i < stop; i++) if (source[i] === '\n') line++;
            push('string', value, start, i, tokenLine);
            continue;
        }

        if (/[A-Za-z_]/.test(ch)) {
            const start = i;
            const tokenLine = line;
            i++;
            while (i < source.length && /[A-Za-z0-9_]/.test(source[i])) i++;
            push('identifier', source.slice(start, i), start, i, tokenLine);
            continue;
        }

        if (/[0-9]/.test(ch)) {
            const start = i;
            const tokenLine = line;
            i++;
            while (i < source.length && /[A-Za-z0-9_.]/.test(source[i])) i++;
            push('number', source.slice(start, i), start, i, tokenLine);
            continue;
        }

        push('symbol', ch, i, i + 1, line);
        i++;
    }

    return tokens;
}

function matchingToken(tokens, startIndex, open, close) {
    let depth = 0;
    for (let i = startIndex; i < tokens.length; i++) {
        if (tokens[i].value === open) depth++;
        else if (tokens[i].value === close) {
            depth--;
            if (depth === 0) return i;
        }
    }
    return -1;
}

function splitArguments(tokens, openIndex, closeIndex) {
    const args = [];
    let start = openIndex + 1;
    let paren = 0, brace = 0, bracket = 0;

    for (let i = start; i < closeIndex; i++) {
        const value = tokens[i].value;
        if (value === '(') paren++;
        else if (value === ')') paren--;
        else if (value === '{') brace++;
        else if (value === '}') brace--;
        else if (value === '[') bracket++;
        else if (value === ']') bracket--;
        else if ((value === ',' || value === ';') && paren === 0 && brace === 0 && bracket === 0) {
            if (i > start) args.push([start, i - 1]);
            start = i + 1;
        }
    }

    if (start < closeIndex) args.push([start, closeIndex - 1]);
    return args;
}

function rawRange(source, tokens, range) {
    if (!range || range[0] > range[1]) return '';
    return source.slice(tokens[range[0]].start, tokens[range[1]].end).trim();
}

function decodeLiteral(tokens, range) {
    if (!range || range[0] > range[1]) return { known: false, value: '' };
    const slice = tokens.slice(range[0], range[1] + 1);

    if (slice.length === 1) {
        const token = slice[0];
        if (token.kind === 'string') return { known: true, value: token.value, type: 'string' };
        if (token.kind === 'number' && !Number.isNaN(Number(token.value))) return { known: true, value: Number(token.value), type: 'number' };
        if (token.value === 'true' || token.value === 'false') return { known: true, value: token.value === 'true', type: 'boolean' };
        if (token.value === 'nil') return { known: true, value: null, type: 'nil' };
    }

    if (slice.length === 2 && (slice[0].value === '-' || slice[0].value === '+') && slice[1].kind === 'number')
        return { known: true, value: Number(slice[0].value + slice[1].value), type: 'number' };

    // Keybind variables commonly use arrays. Decode only positional literal
    // tables; keyed tables and expressions remain unresolved rather than guessed.
    if (slice[0].value === '{' && slice[slice.length - 1].value === '}') {
        const open = range[0];
        const close = matchingToken(tokens, open, '{', '}');
        if (close !== range[1]) return { known: false, value: '' };
        const parts = splitArguments(tokens, open, close);
        const values = [];
        for (const part of parts) {
            const partTokens = tokens.slice(part[0], part[1] + 1);
            if (partTokens.some(token => token.value === '=')) return { known: false, value: '' };
            const item = decodeLiteral(tokens, part);
            if (!item.known) return { known: false, value: '' };
            values.push(item.value);
        }
        return { known: true, value: values, type: 'array' };
    }

    return { known: false, value: '' };
}

function parseTableFields(source, tokens, openIndex, prefix) {
    const closeIndex = matchingToken(tokens, openIndex, '{', '}');
    if (closeIndex < 0) return { fields: [], closeIndex: -1 };
    const fields = [];
    let segmentStart = openIndex + 1;
    let paren = 0, brace = 0, bracket = 0;

    function consume(endIndex) {
        let first = segmentStart;
        while (first <= endIndex && (tokens[first].value === ',' || tokens[first].value === ';')) first++;
        if (first > endIndex) return;
        let equalsIndex = -1;
        let p = 0, b = 0, s = 0;
        for (let j = first; j <= endIndex; j++) {
            const value = tokens[j].value;
            if (value === '(') p++;
            else if (value === ')') p--;
            else if (value === '{') b++;
            else if (value === '}') b--;
            else if (value === '[') s++;
            else if (value === ']') s--;
            else if (value === '=' && p === 0 && b === 0 && s === 0) { equalsIndex = j; break; }
        }
        if (equalsIndex < 0 || equalsIndex + 1 > endIndex) return;
        let key = '';
        if (equalsIndex === first + 1 && tokens[first].kind === 'identifier') key = tokens[first].value;
        else if (equalsIndex === first + 3 && tokens[first].value === '[' && tokens[first + 2].value === ']') {
            if (tokens[first + 1].kind === 'string' || tokens[first + 1].kind === 'number') key = String(tokens[first + 1].value);
        }
        if (!key) return;
        const valueStartIndex = equalsIndex + 1;
        const valueRange = [valueStartIndex, endIndex];
        const path = prefix ? prefix + '.' + key : key;
        const field = {
            key, path,
            raw: rawRange(source, tokens, valueRange),
            literal: decodeLiteral(tokens, valueRange),
            valueStart: tokens[valueStartIndex].start,
            valueEnd: tokens[endIndex].end,
            valueStartIndex,
            segmentStart: tokens[first].start,
            segmentEnd: tokens[endIndex].end,
            line: tokens[first].line,
            isTable: tokens[valueStartIndex].value === '{'
        };
        fields.push(field);
        if (field.isTable) {
            const nested = parseTableFields(source, tokens, valueStartIndex, path);
            field.tableCloseIndex = nested.closeIndex;
            fields.push(...nested.fields);
        }
    }

    for (let i = openIndex + 1; i < closeIndex; i++) {
        const value = tokens[i].value;
        if (value === '(') paren++;
        else if (value === ')') paren--;
        else if (value === '{') brace++;
        else if (value === '}') brace--;
        else if (value === '[') bracket++;
        else if (value === ']') bracket--;
        else if ((value === ',' || value === ';') && paren === 0 && brace === 0 && bracket === 0) {
            consume(i - 1);
            segmentStart = i + 1;
        }
    }
    consume(closeIndex - 1);
    return { fields, closeIndex };
}

function findReturnedTables(source, tokens) {
    const tables = [];
    let paren = 0, brace = 0, bracket = 0, blockDepth = 0;
    for (let i = 0; i < tokens.length - 1; i++) {
        const token = tokens[i], value = token.value;
        if (value === 'return' && blockDepth === 0 && paren === 0 && brace === 0 && bracket === 0 && tokens[i + 1].value === '{') {
            const parsed = parseTableFields(source, tokens, i + 1, '');
            if (parsed.closeIndex >= 0) tables.push({ openIndex: i + 1, closeIndex: parsed.closeIndex, fields: parsed.fields });
        }
        if (token.kind === 'identifier') {
            if (['function', 'if', 'do', 'repeat'].includes(value)) blockDepth++;
            else if (value === 'end' || value === 'until') blockDepth = Math.max(0, blockDepth - 1);
        }
        if (value === '(') paren++;
        else if (value === ')') paren--;
        else if (value === '{') brace++;
        else if (value === '}') brace--;
        else if (value === '[') bracket++;
        else if (value === ']') bracket--;
    }
    return tables;
}

function sectionForLine(source, lineNumber, fallback = 'Other') {
    const lines = String(source || '').split(/\r?\n/);
    for (let index = Math.max(0, Number(lineNumber || 1) - 2), distance = 0; index >= 0 && distance < 100; index--, distance++) {
        const line = lines[index].trim();
        if (!line || !line.startsWith('--') || /^--\s*[-=*_]{2,}\s*$/.test(line)) continue;
        const match = line.match(/^--\s*([A-Za-z][A-Za-z0-9 &/+-]{0,27})\s*$/);
        if (match && !/^Name:/i.test(match[1])) return match[1].trim();
    }
    return fallback;
}

function groupVariables(variables) {
    const groups = Object.create(null);
    for (const item of variables || []) {
        const name = item.group || 'Other';
        if (!groups[name]) groups[name] = [];
        groups[name].push(item);
    }
    const preferred = ['Apps', 'Touchpad', 'Blur', 'Shadow', 'Gaps', 'Window styling', 'Misc', 'Keybinds'];
    return Object.keys(groups).sort((a, b) => {
        const ai = preferred.indexOf(a), bi = preferred.indexOf(b);
        if (ai >= 0 || bi >= 0) return (ai < 0 ? 999 : ai) - (bi < 0 ? 999 : bi);
        return a.localeCompare(b);
    }).map(name => ({ name, items: groups[name] }));
}

function groupKeybinds(keybinds) {
    const groups = Object.create(null);
    const order = [];
    for (const item of keybinds || []) {
        const name = item.group || 'Other';
        if (!groups[name]) { groups[name] = []; order.push(name); }
        groups[name].push(item);
    }
    // Preserve comment-section order from the Lua source instead of sorting
    // headings alphabetically and disconnecting the UI from the file layout.
    return order.map(name => ({ name, items: groups[name] }));
}

function literalArrayItems(raw, absoluteStart) {
    const tokens = tokenize(raw);
    if (!tokens.length || tokens[0].value !== '{' || matchingToken(tokens, 0, '{', '}') !== tokens.length - 1)
        return [];
    return splitArguments(tokens, 0, tokens.length - 1).map(part => {
        const literal = decodeLiteral(tokens, part);
        const start = tokens[part[0]].start;
        const end = tokens[part[1]].end;
        return {
            value: literal.known ? String(literal.value) : '',
            start: absoluteStart + start,
            end: absoluteStart + end,
            editable: literal.known && literal.type === 'string' && part[0] === part[1]
        };
    });
}

function scanVariables(files) {
    const candidates = [];
    for (const file of files || []) {
        const path = String(file.path || '');
        const base = path.slice(path.lastIndexOf('/') + 1);
        // Only the two documented variable layers are configuration sources.
        // In particular, scheme/current.lua is not a user variable table.
        if (base !== 'variables.lua' && base !== 'hypr-vars.lua') continue;
        const source = file.content || '';
        const tables = findReturnedTables(source, tokenize(source));
        if (!tables.length) continue;
        const priority = base === 'hypr-vars.lua' ? 100 : 90;
        for (const field of tables[0].fields) {
            if (field.literal.known && field.literal.type === 'nil') continue;
            candidates.push({
                key: field.path, raw: field.raw, literal: field.literal,
                arrayItems: field.isTable ? literalArrayItems(field.raw, field.valueStart) : [],
                filePath: file.path, source: file.relativePath || file.path,
                line: field.line, group: sectionForLine(source, field.line, 'Other'),
                priority, overridden: base === 'hypr-vars.lua',
                editable: !field.isTable && field.path.indexOf('.') < 0,
                isTable: field.isTable
            });
        }
    }
    const byKey = Object.create(null);
    for (const item of candidates) {
        if (!byKey[item.key]) byKey[item.key] = [];
        byKey[item.key].push(item);
    }
    const result = [];
    for (const key of Object.keys(byKey).sort()) {
        const sources = byKey[key].sort((a, b) => b.priority - a.priority || a.filePath.localeCompare(b.filePath));
        const effective = Object.assign({}, sources[0]);
        const specificGroup = sources.find(item => item.group && item.group !== 'Other');
        effective.group = (specificGroup && specificGroup.group) || effective.group || 'Other';
        effective.sources = sources.map(item => item.source);
        effective.duplicateCount = Math.max(0, sources.length - 1);
        effective.overridden = sources.some(item => item.overridden);
        effective.displayValue = effective.isTable ? '{ … }' : (effective.literal.known ? String(effective.literal.value) : '=' + effective.raw);
        result.push(effective);
    }
    return result;
}

function localExpressions(source, tokens) {
    const locals = Object.create(null);
    for (let i = 0; i < tokens.length - 3; i++) {
        if (tokens[i].value !== 'local' || tokens[i + 1].kind !== 'identifier' || tokens[i + 2].value !== '=') continue;
        const name = tokens[i + 1].value, start = i + 3;
        let end = start, paren = 0, brace = 0, bracket = 0;
        for (; end < tokens.length; end++) {
            const value = tokens[end].value;
            if (end > start && tokens[end].line > tokens[end - 1].line && paren === 0 && brace === 0 && bracket === 0) break;
            if (value === '(') paren++;
            else if (value === ')') paren--;
            else if (value === '{') brace++;
            else if (value === '}') brace--;
            else if (value === '[') bracket++;
            else if (value === ']') bracket--;
            else if (value === ';' && paren === 0 && brace === 0 && bracket === 0) break;
        }
        if (end > start) locals[name] = rawRange(source, tokens, [start, end - 1]);
    }
    return locals;
}

function splitTopLevel(tokens, range, operator) {
    const parts = [];
    let start = range[0], p = 0, b = 0, s = 0;
    for (let i = range[0]; i <= range[1]; i++) {
        const value = tokens[i].value;
        if (value === '(') p++;
        else if (value === ')') p--;
        else if (value === '{') b++;
        else if (value === '}') b--;
        else if (value === '[') s++;
        else if (value === ']') s--;
        const isOperator = operator === '..'
            ? value === '.' && i + 1 < tokens.length && tokens[i + 1].value === '.'
            : value === operator;
        if (p === 0 && b === 0 && s === 0 && isOperator) {
            parts.push([start, i - 1]);
            if (operator === '..') i++;
            start = i + 1;
        }
    }
    if (parts.length) parts.push([start, range[1]]);
    return parts;
}

function resolveExpression(expression, variables, locals, env = {}, depth = 0) {
    if (depth > 12) return { known: false, value: expression };
    const raw = String(expression || '').trim();
    if (!raw) return { known: false, value: '' };
    const tokens = tokenize(raw);
    const range = [0, tokens.length - 1];
    if (!tokens.length) return { known: false, value: raw };

    const literal = decodeLiteral(tokens, range);
    if (literal.known) return literal;

    // Parentheses around a complete expression do not change its value.
    if (tokens[0].value === '(' && matchingToken(tokens, 0, '(', ')') === tokens.length - 1)
        return resolveExpression(raw.slice(1, -1), variables, locals, env, depth + 1);

    const concat = splitTopLevel(tokens, range, '..');
    if (concat.length) {
        const values = concat.map(part => resolveExpression(rawRange(raw, tokens, part), variables, locals, env, depth + 1));
        if (values.every(item => item.known)) return { known: true, value: values.map(item => String(item.value)).join(''), type: 'string' };
        return { known: false, value: raw };
    }

    for (const operator of ['%', '+', '-', '*', '/']) {
        const parts = splitTopLevel(tokens, range, operator);
        if (parts.length === 2) {
            const left = resolveExpression(rawRange(raw, tokens, parts[0]), variables, locals, env, depth + 1);
            const right = resolveExpression(rawRange(raw, tokens, parts[1]), variables, locals, env, depth + 1);
            if (left.known && right.known && Number.isFinite(Number(left.value)) && Number.isFinite(Number(right.value))) {
                const a = Number(left.value), b = Number(right.value);
                if (operator === '%' && b !== 0) return { known: true, value: a % b, type: 'number' };
                if (operator === '+') return { known: true, value: a + b, type: 'number' };
                if (operator === '-') return { known: true, value: a - b, type: 'number' };
                if (operator === '*') return { known: true, value: a * b, type: 'number' };
                if (operator === '/' && b !== 0) return { known: true, value: a / b, type: 'number' };
            }
        }
    }

    const identifier = raw.match(/^(?:vars\.)?([A-Za-z_][A-Za-z0-9_]*)$/);
    if (identifier) {
        const name = identifier[1];
        if (env && Object.prototype.hasOwnProperty.call(env, name)) return { known: true, value: env[name], type: 'loop-value' };
        if (locals && locals[name] !== undefined) return resolveExpression(locals[name], variables, locals, env, depth + 1);
        const variable = variables && variables[name];
        if (variable) {
            if (variable.literal && variable.literal.known) return { known: true, value: variable.literal.value, type: variable.literal.type || 'resolved-variable' };
            const inner = resolveExpression(variable.raw, variables, locals, env, depth + 1);
            return inner.known ? inner : { known: false, value: variable.raw };
        }
    }

    const exec = raw.match(/^hl\.dsp\.exec_cmd\s*\(([\s\S]*)\)$/);
    if (exec) {
        const inner = resolveExpression(exec[1], variables, locals, env, depth + 1);
        return inner.known ? { known: true, value: String(inner.value), type: 'command' } : { known: false, value: raw };
    }
    const global = raw.match(/^hl\.dsp\.global\s*\(([\s\S]*)\)$/);
    if (global) {
        const inner = resolveExpression(global[1], variables, locals, env, depth + 1);
        if (inner.known) return { known: true, value: 'global: ' + inner.value, type: 'global' };
    }
    return { known: false, value: raw };
}

function resolveKeyList(source, tokens, range, variables, locals, env = {}, depth = 0) {
    if (!range || range[0] > range[1] || depth > 12) return [];
    const raw = rawRange(source, tokens, range);
    const slice = tokens.slice(range[0], range[1] + 1);
    if (!slice.length) return [];

    if (slice[0].value === '{') {
        const close = matchingToken(tokens, range[0], '{', '}');
        if (close !== range[1]) return [];
        const parts = splitArguments(tokens, range[0], close);
        return parts.flatMap(part => resolveKeyList(source, tokens, part, variables, locals, env, depth + 1));
    }

    const variableReference = raw.match(/^(?:vars\.)?([A-Za-z_][A-Za-z0-9_]*)$/);
    if (variableReference) {
        const variable = variables && variables[variableReference[1]];
        if (variable && variable.literal && variable.literal.type === 'array') {
            return (variable.arrayItems || []).map(item => ({
                key: item.value,
                start: item.start,
                end: item.end,
                editFilePath: variable.filePath,
                variableName: variableReference[1],
                editable: item.editable,
                fromArrayVariable: true
            })).filter(item => item.key.length > 0);
        }
    }

    const resolved = resolveExpression(raw, variables, locals, env);
    if (resolved.known && Array.isArray(resolved.value)) {
        // A variable-backed array has no one-to-one editable source span.
        return resolved.value.map(value => ({ key: String(value), start: tokens[range[0]].start, end: tokens[range[1]].end, editable: false, fromArrayVariable: true }));
    }
    if (resolved.known && resolved.value !== null && resolved.value !== undefined) {
        const isLiteral = slice.length === 1 && slice[0].kind === 'string';
        return [{
            key: String(resolved.value),
            start: tokens[range[0]].start,
            end: tokens[range[1]].end,
            editable: Object.keys(env).length === 0 && (isLiteral || /^[A-Za-z_][A-Za-z0-9_]*$/.test(raw) || raw.startsWith('vars.')),
            fromArrayVariable: false
        }];
    }
    return [];
}

function loopContexts(tokens) {
    const contexts = [];
    for (let i = 0; i < tokens.length; i++) {
        if (tokens[i].value !== 'for') continue;
        let doIndex = i + 1;
        while (doIndex < tokens.length && tokens[doIndex].value !== 'do') doIndex++;
        if (doIndex >= tokens.length) continue;
        // Count nested Lua blocks to find the matching end. `for` and `while`
        // already account for their `do`, so that token is not double-counted.
        let depth = 1, endIndex = doIndex + 1, loopAwaitingDo = false;
        for (; endIndex < tokens.length; endIndex++) {
            const value = tokens[endIndex].value;
            if (['function', 'if', 'repeat'].includes(value)) depth++;
            else if (value === 'for' || value === 'while') { depth++; loopAwaitingDo = true; }
            else if (value === 'do') {
                if (loopAwaitingDo) loopAwaitingDo = false;
                else depth++;
            } else if (value === 'end' || value === 'until') {
                depth--;
                if (depth === 0) break;
            }
        }
        if (endIndex >= tokens.length) continue;

        const header = tokens.slice(i + 1, doIndex);
        let envs = [];
        const numeric = header.length >= 5 && header[1].value === '=';
        if (numeric) {
            const names = [header[0].value];
            const commas = [];
            for (let j = 2; j < header.length; j++) if (header[j].value === ',') commas.push(j);
            const start = Number(header[2] ? header[2].value : undefined);
            const stopToken = commas.length ? header[commas[0] + 1] : null;
            const stop = Number(stopToken ? stopToken.value : undefined);
            const stepToken = commas.length > 1 ? header[commas[1] + 1] : null;
            const step = commas.length > 1 ? Number(stepToken ? stepToken.value : undefined) : (start <= stop ? 1 : -1);
            if (Number.isFinite(start) && Number.isFinite(stop) && Number.isFinite(step) && step !== 0) {
                for (let value = start, count = 0; (step > 0 ? value <= stop : value >= stop) && count < 100; value += step, count++)
                    envs.push({ [names[0]]: value });
            }
        } else {
            const inIndex = header.findIndex(token => token.value === 'in');
            const names = header.slice(0, inIndex).filter(token => token.kind === 'identifier').map(token => token.value);
            const tableOpen = header.findIndex(token => token.value === '{');
            if (inIndex >= 0 && names.length && tableOpen >= 0) {
                const absoluteOpen = i + 1 + tableOpen;
                const close = matchingToken(tokens, absoluteOpen, '{', '}');
                if (close > absoluteOpen) {
                    const values = decodeLiteral(tokens, [absoluteOpen, close]);
                    if (values.known && Array.isArray(values.value))
                        envs = values.value.map(value => ({ [names[names.length - 1]]: value }));
                }
            }
        }
        if (envs.length) contexts.push({ start: doIndex + 1, end: endIndex - 1, envs });
        i = doIndex;
    }
    return contexts;
}

function contextsForIndex(contexts, index) {
    let combinations = [{}];
    for (const context of contexts.filter(item => index >= item.start && index <= item.end))
        combinations = combinations.flatMap(base => context.envs.map(env => Object.assign({}, base, env)));
    return combinations;
}

function helperFunctionRanges(tokens, helperName) {
    const ranges = [];
    for (let i = 0; i < tokens.length - 1; i++) {
        if (tokens[i].value !== 'function' || tokens[i + 1].value !== helperName) continue;
        let bodyStart = i + 2, paren = 0;
        while (bodyStart < tokens.length) {
            if (tokens[bodyStart].value === '(') paren++;
            else if (tokens[bodyStart].value === ')') {
                paren--;
                if (paren === 0) { bodyStart++; break; }
            }
            bodyStart++;
        }
        let depth = 1, end = bodyStart, loopAwaitingDo = false;
        for (; end < tokens.length; end++) {
            const value = tokens[end].value;
            if (['if', 'repeat'].includes(value)) depth++;
            else if (value === 'function') depth++;
            else if (value === 'for' || value === 'while') { depth++; loopAwaitingDo = true; }
            else if (value === 'do') {
                if (loopAwaitingDo) loopAwaitingDo = false;
                else depth++;
            } else if (value === 'end' || value === 'until') {
                depth--;
                if (depth === 0) break;
            }
        }
        if (end < tokens.length) ranges.push({ start: bodyStart, end });
    }
    return ranges;
}

function precedingName(source, start) {
    const lines = source.slice(0, start).split('\n');
    for (let i = lines.length - 1, distance = 0; i >= 0 && distance < 5; i--, distance++) {
        const line = lines[i].trim();
        if (!line) continue;
        const named = line.match(/^--\s*Name:\s*(.+)$/i);
        if (named) return named[1].trim();
        const comment = line.match(/^--\s*(?!>>>|<<<)(.+)$/);
        if (comment) return comment[1].trim();
        break;
    }
    return '';
}

function managedKeybindId(source, start) {
    const prefix = source.slice(0, start);
    const open = prefix.lastIndexOf('-- >>> URIEL:HYPRLAND:KEYBIND:');
    const close = prefix.lastIndexOf('-- <<< URIEL:HYPRLAND:KEYBIND:');
    if (open < 0 || open < close) return '';
    const markerPrefix = '-- >>> URIEL:HYPRLAND:KEYBIND:';
    const end = prefix.indexOf(' >>>', open + markerPrefix.length);
    return end < 0 ? '' : prefix.slice(open + markerPrefix.length, end).trim();
}

function countKeyLeaves(source, tokens, range, variables, locals, env = {}, depth = 0) {
    if (!range || range[0] > range[1] || depth > 12) return 1;
    const raw = rawRange(source, tokens, range);
    if (tokens[range[0]].value === '{') {
        const close = matchingToken(tokens, range[0], '{', '}');
        if (close === range[1])
            return splitArguments(tokens, range[0], close).reduce((count, part) => count + countKeyLeaves(source, tokens, part, variables, locals, env, depth + 1), 0);
    }
    const resolved = resolveExpression(raw, variables, locals, env);
    return resolved.known && Array.isArray(resolved.value) ? resolved.value.length : 1;
}

function parseKeybinds(file, variables, sourceKind = 'custom', referenceSources = []) {
    if (!file) return { items: [], unresolved: 0 };
    const source = file.content || '';
    const tokens = tokenize(source);
    const locals = localExpressions(source, tokens);
    const loopRanges = loopContexts(tokens);
    const createBindHelpers = helperFunctionRanges(tokens, 'create_bind');
    const variableMap = Object.create(null);
    const variableReferenceCounts = Object.create(null);
    const countReferences = text => {
        const sourceTokens = tokenize(text || '');
        for (let index = 0; index < sourceTokens.length - 2; index++) {
            if (sourceTokens[index].value === 'vars' && sourceTokens[index + 1].value === '.' && sourceTokens[index + 2].kind === 'identifier') {
                const name = sourceTokens[index + 2].value;
                variableReferenceCounts[name] = (variableReferenceCounts[name] || 0) + 1;
            }
        }
    };
    countReferences(source);
    for (const other of referenceSources || []) countReferences(other.content || other);
    for (const item of variables || []) if (!item.key.includes('.')) variableMap[item.key] = item;

    const items = [];
    let unresolved = 0;
    for (let i = 0; i < tokens.length - 1; i++) {
        let callName = '', openIndex = -1;
        if (tokens[i].kind === 'identifier' && tokens[i].value === 'bind' && tokens[i + 1].value === '(' && !(i > 0 && tokens[i - 1].value === '.')) {
            if (i > 0 && tokens[i - 1].value === 'function') continue;
            callName = 'bind'; openIndex = i + 1;
        } else if (tokens[i].value === 'hl' && tokens[i + 1] && tokens[i + 1].value === '.' && tokens[i + 2] && tokens[i + 2].value === 'bind' && tokens[i + 3] && tokens[i + 3].value === '(') {
            callName = 'hl.bind'; openIndex = i + 3;
        } else if (tokens[i].kind === 'identifier' && tokens[i].value === 'create_bind' && tokens[i + 1] && tokens[i + 1].value === '(') {
            if (i > 0 && tokens[i - 1].value === 'function') continue;
            callName = 'create_bind'; openIndex = i + 1;
        }
        if (!callName) continue;
        // The hl.bind call inside the local create_bind helper is the helper's
        // implementation, not a user shortcut. Actual create_bind call sites
        // below are expanded statically instead.
        if (callName === 'hl.bind' && createBindHelpers.some(range => i >= range.start && i <= range.end))
            continue;
        const closeIndex = matchingToken(tokens, openIndex, '(', ')');
        if (closeIndex < 0) { unresolved++; continue; }
        const args = splitArguments(tokens, openIndex, closeIndex);
        if (args.length < 2) { unresolved++; i = closeIndex; continue; }

        const callStart = tokens[i].start;
        const managedId = managedKeybindId(source, callStart);
        const group = managedId ? 'Custom keybinds' : sectionForLine(source, tokens[i].line, sourceKind === 'system' ? 'System' : 'Custom');
        const nameComment = precedingName(source, callStart);
        const environments = contextsForIndex(loopRanges, i);
        const variants = environments.length ? environments : [{}];
        let produced = 0;

        for (const env of variants) {
            const expectedKeys = countKeyLeaves(source, tokens, args[0], variableMap, locals, env);
            const keys = resolveKeyList(source, tokens, args[0], variableMap, locals, env);
            if (keys.length < expectedKeys) unresolved += expectedKeys - keys.length;
            for (const keyInfo of keys) {
                produced++;
                const commandRaw = rawRange(source, tokens, args[1]);
                const commandValue = resolveExpression(commandRaw, variableMap, locals, env);
                const stableId = managedId || (sourceKind + ':' + tokens[i].line + ':' + produced + ':' + keyInfo.key.toLowerCase().replace(/[^a-z0-9]+/g, '_'));
                items.push({
                    id: stableId,
                    name: managedId ? (nameComment || managedId.replace(/[-_]/g, ' ')) : (nameComment && nameComment !== group ? nameComment : keyInfo.key),
                    key: keyInfo.key,
                    command: commandValue.known ? String(commandValue.value) : commandRaw,
                    commandResolved: commandValue.known,
                    callName,
                    source: file.relativePath || file.path,
                    filePath: file.path,
                    line: tokens[i].line,
                    group,
                    managed: !!managedId,
                    raw: rawRange(source, tokens, [i, closeIndex]),
                    keyStart: keyInfo.start,
                    keyEnd: keyInfo.end,
                    editFilePath: keyInfo.editFilePath || file.path,
                    sourceEditable: keyInfo.editable && !Object.keys(env).length
                        && (!keyInfo.fromArrayVariable || (sourceKind === 'system' && variableReferenceCounts[keyInfo.variableName] === 1)),
                    loopGenerated: Object.keys(env).length > 0
                });
            }
        }
        i = closeIndex;
    }
    items.sort((a, b) => a.line - b.line || a.key.localeCompare(b.key));
    return { items, unresolved };
}

function quoteLua(value) {
    return '"' + String(value).replace(/\\/g, '\\\\').replace(/"/g, '\\"').replace(/\r/g, '\\r').replace(/\n/g, '\\n').replace(/\t/g, '\\t') + '"';
}

function encodeLuaValue(input) {
    const value = String(input).trim();
    if (value.startsWith('=')) return value.slice(1).trim();
    if (/^(true|false|nil)$/.test(value)) return value;
    if (/^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/.test(value)) return value;
    if ((value.startsWith('"') && value.endsWith('"')) || (value.startsWith("'") && value.endsWith("'"))) return value;
    if (value.startsWith('{') && value.endsWith('}')) return value;
    return quoteLua(value);
}

function findRootTable(source) {
    const tokens = tokenize(source), tables = findReturnedTables(source, tokens);
    if (!tables.length) return null;
    const table = tables[0];
    return { tokens, table, fields: table.fields, closeOffset: tokens[table.closeIndex].start };
}

function setRootVariable(source, key, rawValue) {
    if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(key)) return { ok: false, error: 'Variable names must be Lua identifiers.' };
    if (!source.trim()) source = 'return {\n}\n';
    const parsed = findRootTable(source);
    if (!parsed) return { ok: false, error: 'This file has no simple top-level returned table. It was left untouched.' };
    const existing = parsed.fields.find(field => field.path === key && !field.path.includes('.'));
    if (existing) return { ok: true, content: source.slice(0, existing.valueStart) + rawValue + source.slice(existing.valueEnd) };
    return { ok: true, content: source.slice(0, parsed.closeOffset) + '\n    ' + key + ' = ' + rawValue + ',\n' + source.slice(parsed.closeOffset) };
}

function makeKeybindBlock(id, name, key, command) {
    const safeId = String(id).replace(/[^A-Za-z0-9_-]/g, '-');
    const safeName = String(name).replace(/[\r\n]+/g, ' ').trim();
    return '-- >>> URIEL:HYPRLAND:KEYBIND:' + safeId + ' >>>\n'
        + '-- Name: ' + safeName + '\n'
        + 'hl.bind(' + quoteLua(key) + ', hl.dsp.exec_cmd(' + quoteLua(command) + '))\n'
        + '-- <<< URIEL:HYPRLAND:KEYBIND:' + safeId + ' <<<';
}

function replaceManagedBlock(source, id, replacement) {
    const escaped = String(id).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const pattern = new RegExp('^-- >>> URIEL:HYPRLAND:KEYBIND:' + escaped + ' >>>\\r?\\n[\\s\\S]*?^-- <<< URIEL:HYPRLAND:KEYBIND:' + escaped + ' <<<', 'm');
    if (!pattern.test(source)) return { ok: false, error: 'Managed keybind block not found; no changes were made.' };
    return { ok: true, content: source.replace(pattern, () => replacement) };
}

function removeManagedBlock(source, id) {
    const result = replaceManagedBlock(source, id, '');
    return result.ok ? { ok: true, content: result.content.replace(/\n{3,}/g, '\n\n') } : result;
}

function hasModuleRequire(source, moduleName) {
    const tokens = tokenize(source);
    for (let i = 0; i < tokens.length - 1; i++) {
        if (tokens[i].value !== 'require') continue;
        if (tokens[i + 1].value === '(' && tokens[i + 2] && tokens[i + 2].kind === 'string' && tokens[i + 2].value === moduleName) return true;
        if (tokens[i + 1] && tokens[i + 1].kind === 'string' && tokens[i + 1].value === moduleName) return true;
    }
    return false;
}

function appendBindLoader(source) {
    if (hasModuleRequire(source, 'hypr-binds')) return { ok: true, content: source, changed: false };
    const block = '-- >>> URIEL:HYPRLAND:LOAD-BINDS >>>\nrequire("hypr-binds")\n-- <<< URIEL:HYPRLAND:LOAD-BINDS <<<';
    return { ok: true, content: source.trim().length ? source.replace(/\s*$/, '\n\n') + block + '\n' : block + '\n', changed: true };
}

function replaceKeyExpression(source, item, key) {
    if (!item || !item.sourceEditable || !Number.isInteger(item.keyStart) || !Number.isInteger(item.keyEnd) || item.keyStart < 0 || item.keyEnd <= item.keyStart || item.keyEnd > source.length)
        return { ok: false, error: 'This generated or dynamic shortcut has no safe one-to-one source expression.' };
    return { ok: true, content: source.slice(0, item.keyStart) + quoteLua(key) + source.slice(item.keyEnd) };
}
