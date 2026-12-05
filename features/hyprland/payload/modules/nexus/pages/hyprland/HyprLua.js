.pragma library

// HyprLua is a static Lua reader/editor helper. It deliberately never evaluates
// user configuration: evaluating arbitrary files from ~/.config would execute
// user code merely because a Nexus page was opened.
//
// Supported read shapes:
//   - top-level `return { key = literalOrExpression, ... }` tables for variables;
//   - `bind(...)`, `hl.bind(...)`, and static `create_bind(...)` call sites;
//   - simple local aliases, `vars.someName`, and literal key arrays used by those calls.
//
// Unsupported/dynamic Lua (including loop-generated shortcuts) remains visible in
// the User configuration editor, but is not guessed at by structured views.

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

    if (slice.length === 2 && (slice[0].value === '-' || slice[0].value === '+') && slice[1].kind === 'number') {
        return { known: true, value: Number(slice[0].value + slice[1].value), type: 'number' };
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
        if (equalsIndex === first + 1 && tokens[first].kind === 'identifier') {
            key = tokens[first].value;
        } else if (equalsIndex === first + 3 && tokens[first].value === '[' && tokens[first + 2].value === ']') {
            if (tokens[first + 1].kind === 'string' || tokens[first + 1].kind === 'number') key = String(tokens[first + 1].value);
        }
        if (!key) return;

        const valueStartIndex = equalsIndex + 1;
        const valueEndIndex = endIndex;
        const valueRange = [valueStartIndex, valueEndIndex];
        const path = prefix ? prefix + '.' + key : key;
        const field = {
            key,
            path,
            raw: rawRange(source, tokens, valueRange),
            literal: decodeLiteral(tokens, valueRange),
            valueStart: tokens[valueStartIndex].start,
            valueEnd: tokens[valueEndIndex].end,
            valueStartIndex,
            segmentStart: tokens[first].start,
            segmentEnd: tokens[endIndex].end,
            line: tokens[first].line,
            isTable: tokens[valueStartIndex].value === '{'
        };
        fields.push(field);

        // Flatten nested table fields for discovery, while retaining the parent
        // field as a value so the UI can show it as a table-valued variable.
        if (field.isTable) {
            const nested = parseTableFields(source, tokens, valueStartIndex, path);
            field.tableCloseIndex = nested.closeIndex;
            for (const child of nested.fields) fields.push(child);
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

    // Track Lua block keywords as well as delimiters. This prevents a `return`
    // inside a function/if/do block from being mistaken for a module's export.
    for (let i = 0; i < tokens.length - 1; i++) {
        const token = tokens[i];
        const value = token.value;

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

function variablePriority(file) {
    // Caelestia's hypr-vars.lua is the explicit user override layer. The
    // upstream-style variables.lua is the defaults layer. Other returned
    // tables remain discoverable but rank below those two known files.
    const path = file.path || '';
    if (path.endsWith('/hypr-vars.lua')) return 100;
    if (path.endsWith('/variables.lua')) return 90;
    if (path.indexOf('/.config/caelestia/') >= 0) return 70;
    return 60;
}


function sectionForLine(source, lineNumber, fallback = 'Other') {
    // Section labels in Caelestia's Lua files are ordinary short comments
    // (for example `-- Apps` or `-- Window styling`). Keep walking across
    // earlier fields so every entry in a section inherits the same heading.
    // Long explanatory comments and divider art are deliberately ignored.
    const lines = String(source || '').split(/\r?\n/);
    for (let index = Math.max(0, Number(lineNumber || 1) - 2), distance = 0; index >= 0 && distance < 100; index--, distance++) {
        const line = lines[index].trim();
        if (!line || !line.startsWith('--')) continue;
        if (/^--\s*[-=*_]{2,}\s*$/.test(line)) continue;
        const match = line.match(/^--\s*([A-Za-z][A-Za-z0-9 &/+-]{0,27})\s*$/);
        if (match) {
            const label = match[1].trim();
            if (!label.startsWith('>>>') && !label.startsWith('<<<') && !/^Name:/i.test(label))
                return label;
        }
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
    for (const item of keybinds || []) {
        const name = item.group || (item.managed ? 'Custom keybinds' : 'Other');
        if (!groups[name]) groups[name] = [];
        groups[name].push(item);
    }
    return Object.keys(groups).sort((a, b) => a.localeCompare(b)).map(name => ({ name, items: groups[name] }));
}

function scanVariables(files) {
    const candidates = [];

    for (const file of files) {
        if (!file.path.endsWith('.lua')) continue;
        const source = file.content || '';
        const tokens = tokenize(source);
        const tables = findReturnedTables(source, tokens);
        if (!tables.length) continue;

        // Only the first top-level returned table is treated as the module's
        // exported variable table. Function-local return tables are excluded.
        for (const field of tables[0].fields) {
            if (field.literal.known && field.literal.type === 'nil') continue;
            candidates.push({
                key: field.path,
                raw: field.raw,
                literal: field.literal,
                filePath: file.path,
                source: file.relativePath || file.path,
                line: field.line,
                group: sectionForLine(source, field.line, 'Other'),
                priority: variablePriority(file),
                overridden: file.path.endsWith('/hypr-vars.lua'),
                editable: !field.isTable && field.path.indexOf('.') < 0,
                isTable: field.isTable
            });
        }
    }

    // A key may be defined in several files. Resolve one effective value by
    // priority, but retain every source so duplicate definitions stay visible.
    const byKey = Object.create(null);
    for (const item of candidates) {
        if (!byKey[item.key]) byKey[item.key] = [];
        byKey[item.key].push(item);
    }

    const result = [];
    for (const key of Object.keys(byKey).sort()) {
        const sources = byKey[key].sort((a, b) => b.priority - a.priority || a.filePath.localeCompare(b.filePath));
        const effective = Object.assign({}, sources[0]);
        // Prefer the winning source's group, but inherit a useful section from
        // a lower-priority definition when an override file has no comments.
        effective.group = sources.find(source => source.group && source.group !== 'Other')?.group || effective.group || 'Other';
        effective.sources = sources.map(source => source.source);
        effective.duplicateCount = Math.max(0, sources.length - 1);
        effective.overridden = sources.some(source => source.filePath.endsWith('/hypr-vars.lua'));
        effective.displayValue = effective.isTable ? '{ … }' : (effective.literal.known ? String(effective.literal.value) : '=' + effective.raw);
        result.push(effective);
    }

    return result;
}

function localExpressions(source, tokens) {
    // Resolve simple `local name = expression` aliases used in hypr-binds.lua.
    // This is intentionally not a full Lua scope engine; later assignments and
    // shadowed locals are left as raw expressions rather than guessed.
    const locals = Object.create(null);

    for (let i = 0; i < tokens.length - 3; i++) {
        if (tokens[i].value !== 'local' || tokens[i + 1].kind !== 'identifier' || tokens[i + 2].value !== '=') continue;
        const name = tokens[i + 1].value;
        const start = i + 3;
        let end = start;
        let paren = 0, brace = 0, bracket = 0;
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

function resolveExpression(expression, variables, locals, depth = 0) {
    // Limit alias chasing so cyclic locals or self-references cannot recurse.
    if (depth > 5) return { known: false, value: expression };
    const raw = String(expression || '').trim();
    if (!raw) return { known: false, value: '' };

    const tokens = tokenize(raw);
    const literal = decodeLiteral(tokens, [0, tokens.length - 1]);
    if (literal.known) return literal;

    const variableMatch = raw.match(/^(?:vars\.)?([A-Za-z_][A-Za-z0-9_]*)$/);
    if (variableMatch) {
        const name = variableMatch[1];
        if (locals && locals[name] !== undefined) return resolveExpression(locals[name], variables, locals, depth + 1);
        const variable = variables && variables[name];
        if (variable) {
            if (variable.literal && variable.literal.known) return { known: true, value: String(variable.literal.value), type: 'resolved-variable' };
            return { known: true, value: variable.raw, type: 'resolved-expression' };
        }
    }

    // Resolve the common executable-command wrapper without executing it.
    const call = raw.match(/^hl\.dsp\.exec_cmd\s*\(([\s\S]*)\)$/);
    if (call) {
        const inner = tokenize(call[1]);
        const innerLiteral = decodeLiteral(inner, [0, inner.length - 1]);
        if (innerLiteral.known) return { known: true, value: String(innerLiteral.value), type: 'command' };
        return resolveExpression(call[1], variables, locals, depth + 1);
    }

    const globalCall = raw.match(/^hl\.dsp\.global\s*\(\s*([\s\S]*)\s*\)$/);
    if (globalCall) {
        const inner = tokenize(globalCall[1]);
        const innerLiteral = decodeLiteral(inner, [0, inner.length - 1]);
        if (innerLiteral.known) return { known: true, value: 'global: ' + innerLiteral.value, type: 'global' };
    }

    return { known: false, value: raw };
}

function resolveKeyList(source, tokens, range, variables, locals, depth = 0) {
    // Resolve only the key argument to the known create_bind helper. This is a
    // small static expansion, not Lua execution: literal strings, variable
    // references, and nested array tables are supported; loop/function values
    // remain omitted instead of being guessed.
    if (!range || range[0] > range[1] || depth > 5) return [];
    const raw = rawRange(source, tokens, range);
    if (!raw) return [];
    const slice = tokens.slice(range[0], range[1] + 1);

    if (slice[0]?.value === '{') {
        const close = matchingToken(tokens, range[0], '{', '}');
        if (close !== range[1]) return [];
        const parts = splitArguments(tokens, range[0], close);
        return parts.flatMap(part => resolveKeyList(source, tokens, part, variables, locals, depth + 1));
    }

    const literal = decodeLiteral(tokens, range);
    if (literal.known && literal.type === 'string') return [literal.value];

    const variableMatch = raw.match(/^(?:vars\.)?([A-Za-z_][A-Za-z0-9_]*)$/);
    if (variableMatch) {
        const name = variableMatch[1];
        if (locals && locals[name] !== undefined) {
            const localTokens = tokenize(locals[name]);
            return resolveKeyList(locals[name], localTokens, [0, localTokens.length - 1], variables, locals, depth + 1);
        }
        const variable = variables && variables[name];
        if (variable) {
            const valueTokens = tokenize(variable.raw);
            return resolveKeyList(variable.raw, valueTokens, [0, valueTokens.length - 1], variables, locals, depth + 1);
        }
    }

    // Resolve straightforward concatenations when every segment is static.
    let segments = [], start = range[0], paren = 0, brace = 0, bracket = 0;
    for (let i = range[0]; i <= range[1]; i++) {
        const value = tokens[i].value;
        if (value === '(') paren++;
        else if (value === ')') paren--;
        else if (value === '{') brace++;
        else if (value === '}') brace--;
        else if (value === '[') bracket++;
        else if (value === ']') bracket--;
        else if (value === '.' && tokens[i + 1]?.value === '.' && paren === 0 && brace === 0 && bracket === 0) {
            if (start <= i - 1) segments.push([start, i - 1]);
            i++;
            start = i + 1;
        }
    }
    if (segments.length) {
        if (start <= range[1]) segments.push([start, range[1]]);
        const values = segments.map(part => resolveKeyList(source, tokens, part, variables, locals, depth + 1));
        if (values.every(part => part.length === 1)) return [values.map(part => part[0]).join('')];
    }

    const resolved = resolveExpression(raw, variables, locals);
    if (resolved.known && resolved.value !== undefined && resolved.value !== null)
        return [String(resolved.value)];
    if (resolved.type === 'resolved-expression' && String(resolved.value) !== raw) {
        const valueTokens = tokenize(String(resolved.value));
        return resolveKeyList(String(resolved.value), valueTokens, [0, valueTokens.length - 1], variables, locals, depth + 1);
    }
    return [];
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
    if (end < 0) return '';
    return prefix.slice(open + markerPrefix.length, end).trim();
}

function parseKeybinds(files, variables) {
    const vars = Object.create(null);
    for (const item of variables) {
        // Only unqualified variable names can resolve `vars.foo` references.
        if (item.key.indexOf('.') < 0) vars[item.key] = item;
    }

    const result = [];
    for (const file of files) {
        if (!file.path.endsWith('.lua')) continue;
        const source = file.content || '';
        const tokens = tokenize(source);
        const locals = localExpressions(source, tokens);

        for (let i = 0; i < tokens.length - 1; i++) {
            let callName = '';
            let openIndex = -1;

            if (tokens[i].kind === 'identifier' && tokens[i].value === 'bind' && tokens[i + 1].value === '(') {
                // Ignore a local/function declaration, not an invocation.
                if (i > 0 && tokens[i - 1].value === 'function') continue;
                callName = 'bind';
                openIndex = i + 1;
            } else if (tokens[i].value === 'hl' && tokens[i + 1]?.value === '.' && tokens[i + 2]?.value === 'bind' && tokens[i + 3]?.value === '(') {
                if (i > 0 && tokens[i - 1].value === 'function') continue;
                callName = 'hl.bind';
                openIndex = i + 3;
            } else if (tokens[i].kind === 'identifier' && tokens[i].value === 'create_bind' && tokens[i + 1]?.value === '(') {
                if (i > 0 && tokens[i - 1].value === 'function') continue;
                callName = 'create_bind';
                openIndex = i + 1;
            }

            if (!callName) continue;
            const closeIndex = matchingToken(tokens, openIndex, '(', ')');
            if (closeIndex < 0) continue;
            const args = splitArguments(tokens, openIndex, closeIndex);
            if (args.length < 2) continue;

            const callStart = tokens[i].start;
            const managedId = managedKeybindId(source, callStart);
            const group = managedId ? 'Custom keybinds' : sectionForLine(source, tokens[i].line, 'Other');
            const commentName = precedingName(source, callStart);
            const keyExpressions = callName === 'create_bind'
                ? resolveKeyList(source, tokens, args[0], vars, locals)
                : (() => {
                    const key = resolveExpression(rawRange(source, tokens, args[0]), vars, locals);
                    return key.known && String(key.value).trim() ? [String(key.value)] : [];
                })();
            // Dynamic keys (notably loop variables and function parameters) are
            // omitted rather than shown as if they were actual shortcuts.
            if (!keyExpressions.length) { i = closeIndex; continue; }

            const commandExpression = rawRange(source, tokens, args[1]);
            const command = resolveExpression(commandExpression, vars, locals);
            for (const resolvedKey of keyExpressions) {
                const name = managedId
                    ? managedId.replace(/[-_]/g, ' ')
                    : (commentName && commentName !== group ? commentName : resolvedKey);
                result.push({
                    id: managedId,
                    name,
                    key: String(resolvedKey),
                    command: String(command.value),
                    commandResolved: command.known,
                    callName,
                    source: file.relativePath || file.path,
                    filePath: file.path,
                    line: tokens[i].line,
                    group,
                    managed: !!managedId,
                    raw: rawRange(source, tokens, [i, closeIndex])
                });
            }
            i = closeIndex;
        }
    }

    result.sort((a, b) => a.name.localeCompare(b.name) || a.key.localeCompare(b.key));
    return result;
}

function quoteLua(value) {
    // Always emit a double-quoted Lua string with escaped control characters.
    return '"' + String(value).replace(/\\/g, '\\\\').replace(/"/g, '\\"').replace(/\r/g, '\\r').replace(/\n/g, '\\n').replace(/\t/g, '\\t') + '"';
}

function encodeLuaValue(input) {
    // Prefixing an input with '=' is the explicit escape hatch for Lua
    // expressions such as `=scheme.primary`; ordinary text is stored as a string.
    const value = String(input).trim();
    if (value.startsWith('=')) return value.slice(1).trim();
    if (/^(true|false|nil)$/.test(value)) return value;
    if (/^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/.test(value)) return value;
    if ((value.startsWith('"') && value.endsWith('"')) || (value.startsWith("'") && value.endsWith("'"))) return value;
    if (value.startsWith('{') && value.endsWith('}')) return value;
    return quoteLua(value);
}

function findRootTable(source) {
    const tokens = tokenize(source);
    const tables = findReturnedTables(source, tokens);
    if (!tables.length) return null;
    const table = tables[0];
    return { tokens, table, fields: table.fields, closeOffset: tokens[table.closeIndex].start };
}

function setRootVariable(source, key, rawValue) {
    if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(key)) return { ok: false, error: 'Variable names must be Lua identifiers.' };
    if (!source.trim()) source = 'return {\n}\n';

    const parsed = findRootTable(source);
    if (!parsed) return { ok: false, error: 'This file has no simple top-level returned table. It was left untouched.' };

    const existing = parsed.fields.find(field => field.path === key && field.path.indexOf('.') < 0);
    if (existing) {
        // Replace only the value token range; comments, spacing, and other keys survive.
        return { ok: true, content: source.slice(0, existing.valueStart) + rawValue + source.slice(existing.valueEnd) };
    }

    // New variables are appended to the root table. This does not reorder or
    // rewrite existing entries, though it cannot infer a category/comment group.
    const insertion = '\n    ' + key + ' = ' + rawValue + ',\n';
    return { ok: true, content: source.slice(0, parsed.closeOffset) + insertion + source.slice(parsed.closeOffset) };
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
    if (!result.ok) return result;
    // Collapse only excess blank lines created at the removed block boundary.
    return { ok: true, content: result.content.replace(/\n{3,}/g, '\n\n') };
}

function hasModuleRequire(source, moduleName) {
    // Token-based detection ignores commented-out `require` examples.
    const tokens = tokenize(source);
    for (let i = 0; i < tokens.length - 1; i++) {
        if (tokens[i].value !== 'require') continue;
        if (tokens[i + 1].value === '(' && tokens[i + 2]?.kind === 'string' && tokens[i + 2].value === moduleName)
            return true;
        if (tokens[i + 1]?.kind === 'string' && tokens[i + 1].value === moduleName)
            return true;
    }
    return false;
}

function appendBindLoader(source) {
    if (hasModuleRequire(source, 'hypr-binds')) return { ok: true, content: source, changed: false };
    const block = '-- >>> URIEL:HYPRLAND:LOAD-BINDS >>>\nrequire("hypr-binds")\n-- <<< URIEL:HYPRLAND:LOAD-BINDS <<<';
    const next = source.trim().length ? source.replace(/\s*$/, '\n\n') + block + '\n' : block + '\n';
    return { ok: true, content: next, changed: true };
}
