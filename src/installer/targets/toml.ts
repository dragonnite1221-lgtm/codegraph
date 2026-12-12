/**
 * Tiny TOML helpers — just enough to inject / replace / remove a
 * single dotted-key table block (`[mcp_servers.codegraph]`) inside an
 * existing `~/.codex/config.toml`. We deliberately do NOT try to be a
 * general TOML parser/serializer; that would mean pulling in a
 * dependency (~50KB) for ~6 lines of output.
 *
 * Strategy: treat the file as text. Find the `[mcp_servers.codegraph]`
 * header line, splice it (and the lines that follow it until the next
 * `[...]` or `[[...]]` header or EOF) in or out. Everything outside that block is
 * preserved verbatim, byte-for-byte.
 *
 * Limitations (acceptable for our narrow use):
 *   - Only handles top-level table boundaries; not
 *     subtables nested inside `[mcp_servers]` itself (we always write
 *     the full dotted key `[mcp_servers.codegraph]`).
 *   - Doesn't validate sibling TOML — if the file is malformed
 *     elsewhere, our injection won't fix it but won't make it worse.
 *   - Quotes string values with double quotes; escapes `\` and `"`.
 */

/**
 * Serialize a record into the body lines of a TOML table. Values
 * supported: string, string[]. Other types throw — the codex MCP
 * config only needs these two.
 */
export function serializeTomlTableBody(values: Record<string, string | string[]>): string {
  const lines: string[] = [];
  for (const [key, value] of Object.entries(values)) {
    if (typeof value === 'string') {
      lines.push(`${key} = ${quoteString(value)}`);
    } else if (Array.isArray(value) && value.every((v) => typeof v === 'string')) {
      const parts = value.map(quoteString).join(', ');
      lines.push(`${key} = [${parts}]`);
    } else {
      throw new Error(`Unsupported TOML value type for key "${key}"`);
    }
  }
  return lines.join('\n');
}

function quoteString(s: string): string {
  // TOML basic strings: escape backslash, double-quote, and control chars.
  // Payloads today are paths/args, but escaping control chars defensively keeps
  // the output valid TOML even if an unexpected value slips through.
  const escaped = s
    .replace(/\\/g, '\\\\')
    .replace(/"/g, '\\"')
    .replace(/\n/g, '\\n')
    .replace(/\r/g, '\\r')
    .replace(/\t/g, '\\t')
    // Remaining C0 control chars → \uXXXX.
    .replace(/[\x00-\x08\x0b\x0c\x0e-\x1f]/g, ch =>
      '\\u' + ch.charCodeAt(0).toString(16).padStart(4, '0'));
  return '"' + escaped + '"';
}

/**
 * Build a full table block: header line + body. Suitable for direct
 * insertion into a TOML file.
 */
export function buildTomlTable(header: string, values: Record<string, string | string[]>): string {
  return `[${header}]\n${serializeTomlTableBody(values)}`;
}

/**
 * Insert or replace a top-level dotted-key TOML table block in the
 * given file content. Preserves all other content verbatim.
 *
 * Returns `'inserted'` when the table was newly added, `'replaced'`
 * when an existing one was rewritten, `'unchanged'` when the
 * existing block already matches `block` byte-for-byte.
 */
export function upsertTomlTable(
  fileContent: string,
  header: string,
  block: string,
): { content: string; action: 'inserted' | 'replaced' | 'unchanged' } {
  const headerLine = `[${header}]`;
  const headerIdx = findHeaderIndex(fileContent, headerLine);

  if (headerIdx === -1) {
    // Insert at end with separating blank line if there's existing content.
    const trimmed = fileContent.trimEnd();
    const sep = trimmed.length > 0 ? '\n\n' : '';
    return {
      content: trimmed + sep + block + '\n',
      action: 'inserted',
    };
  }

  // Find the end of this block: next `[...]` header (at line start) or EOF.
  const blockEnd = findNextTableHeader(fileContent, headerIdx + headerLine.length);
  const existingBlock = fileContent.substring(headerIdx, blockEnd).replace(/\n+$/, '');

  if (existingBlock === block) {
    return { content: fileContent, action: 'unchanged' };
  }

  const before = fileContent.substring(0, headerIdx);
  const after = fileContent.substring(blockEnd);
  // Trim trailing blank lines from `before` (we'll re-add one) and
  // leading blank lines from `after` so the file shape stays clean.
  const beforeClean = before.replace(/\n+$/, '');
  const afterClean = after.replace(/^\n+/, '');
  const sepBefore = beforeClean.length > 0 ? '\n\n' : '';
  const sepAfter = afterClean.length > 0 ? '\n\n' : '\n';
  return {
    content: beforeClean + sepBefore + block + sepAfter + afterClean,
    action: 'replaced',
  };
}

/**
 * Remove a top-level dotted-key TOML table block. Returns the
 * possibly-empty new content + an action flag.
 */
export function removeTomlTable(
  fileContent: string,
  header: string,
): { content: string; action: 'removed' | 'not-found' } {
  const headerLine = `[${header}]`;
  const headerIdx = findHeaderIndex(fileContent, headerLine);
  if (headerIdx === -1) return { content: fileContent, action: 'not-found' };

  const blockEnd = findNextTableHeader(fileContent, headerIdx + headerLine.length);
  const before = fileContent.substring(0, headerIdx).replace(/\n+$/, '');
  const after = fileContent.substring(blockEnd).replace(/^\n+/, '');
  const joined = before + (before && after ? '\n\n' : '') + after;
  return { content: joined, action: 'removed' };
}

/**
 * Yield headers outside value arrays and multi-line strings. A bracketed line
 * in a value is content, even when it looks like a valid table header.
 */
function* tableHeaders(content: string): Generator<{ index: number; header: string }> {
  // Quoted key components can contain brackets or a comment marker.
  const key = /(?:"(?:\\[^\r\n]|[^"\\])*"|'[^']*'|[A-Za-z0-9_-]+)/.source;
  const path = key + '(?:[ \\t]*\\.[ \\t]*' + key + ')*';
  const headerLine = new RegExp('^[ \\t]*(\\[\\[[ \\t]*' + path + '[ \\t]*\\]\\]|\\[[ \\t]*' + path + '[ \\t]*\\])[ \\t]*(?:#.*)?\\r?$');
  let arrayDepth = 0;
  let quote: '"' | "'" | '' = '';
  let multiline = false;

  for (let start = 0; start < content.length;) {
    const next = content.indexOf('\n', start);
    const end = next < 0 ? content.length : next;
    const line = content.slice(start, end);
    if (!quote && arrayDepth === 0) {
      const header = headerLine.exec(line)?.[1];
      if (header !== undefined) {
        yield { index: start, header };
        start = end + 1;
        continue;
      }
    }
    for (let cursor = 0; cursor < line.length; cursor++) {
      const ch = line[cursor];
      if (quote) {
        if (quote === '"' && ch === '\\') { cursor++; continue; }
        if (ch !== quote) continue;
        if (multiline && line.slice(cursor, cursor + 3) !== quote.repeat(3)) continue;
        if (multiline) while (line[cursor + 1] === quote) cursor++;
        quote = '';
        multiline = false;
      } else if (ch === '#') {
        break;
      } else if (ch === '"' || ch === "'") {
        quote = ch;
        multiline = line.slice(cursor, cursor + 3) === ch.repeat(3);
        if (multiline) cursor += 2;
      } else if (ch === '[') {
        arrayDepth++;
      } else if (ch === ']') {
        arrayDepth = Math.max(0, arrayDepth - 1);
      }
    }
    if (!multiline) quote = '';
    start = end + 1;
  }
}

/** Find the actual managed table, not a matching line in a value or key prefix. */
function findHeaderIndex(content: string, headerLine: string): number {
  for (const { index, header } of tableHeaders(content)) {
    if (header === headerLine) return index;
  }
  return -1;
}

/** Find the next real table or array-of-tables header, or EOF. */
function findNextTableHeader(content: string, from: number): number {
  for (const { index } of tableHeaders(content)) {
    if (index >= from) return index;
  }
  return content.length;
}
