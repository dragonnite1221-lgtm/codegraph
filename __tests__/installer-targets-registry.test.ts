import { describe, it, expect, beforeEach, afterEach } from 'vitest';
import * as fs from 'fs';
import * as path from 'path';
import * as os from 'os';
import { ALL_TARGETS, getTarget, resolveTargetFlag } from '../src/installer/targets/registry';
import { upsertTomlTable, removeTomlTable, buildTomlTable } from '../src/installer/targets/toml';
import { mkTmpDir, setHome, listAllFiles } from './installer-targets-helpers';

describe('Installer targets — registry', () => {
  it('getTarget returns the right target for each id', () => {
    expect(getTarget('claude')?.id).toBe('claude');
    expect(getTarget('cursor')?.id).toBe('cursor');
    expect(getTarget('codex')?.id).toBe('codex');
    expect(getTarget('opencode')?.id).toBe('opencode');
    expect(getTarget('not-a-real-target')).toBeUndefined();
  });

  it('resolveTargetFlag handles auto/all/none/csv', () => {
    expect(resolveTargetFlag('none', 'global')).toEqual([]);
    expect(resolveTargetFlag('all', 'global').length).toBe(ALL_TARGETS.length);
    const csv = resolveTargetFlag('claude,cursor', 'global');
    expect(csv.map((t) => t.id)).toEqual(['claude', 'cursor']);
  });

  it('resolveTargetFlag throws on unknown id', () => {
    expect(() => resolveTargetFlag('claude,bogus', 'global')).toThrow(/Unknown --target/);
  });
});

describe('Installer targets — TOML serializer (Codex backbone)', () => {
  it('builds a [mcp_servers.codegraph] block with command + args', () => {
    const block = buildTomlTable('mcp_servers.codegraph', {
      command: 'codegraph',
      args: ['serve', '--mcp'],
    });
    expect(block).toContain('[mcp_servers.codegraph]');
    expect(block).toContain('command = "codegraph"');
    expect(block).toContain('args = ["serve", "--mcp"]');
  });

  it('upsert inserts into empty content', () => {
    const block = buildTomlTable('mcp_servers.codegraph', { command: 'codegraph', args: ['serve'] });
    const { content, action } = upsertTomlTable('', 'mcp_servers.codegraph', block);
    expect(action).toBe('inserted');
    expect(content.startsWith('[mcp_servers.codegraph]')).toBe(true);
  });

  it('upsert is idempotent — second call returns unchanged', () => {
    const block = buildTomlTable('mcp_servers.codegraph', { command: 'codegraph', args: ['serve'] });
    const first = upsertTomlTable('', 'mcp_servers.codegraph', block);
    const second = upsertTomlTable(first.content, 'mcp_servers.codegraph', block);
    expect(second.action).toBe('unchanged');
    expect(second.content).toBe(first.content);
  });

  it('upsert replaces an existing block in place, preserving sibling tables', () => {
    const existing = [
      '[other_table]',
      'foo = "bar"',
      '',
      '[mcp_servers.codegraph]',
      'command = "old-codegraph"',
      'args = ["old"]',
      '',
      '[zzz]',
      'baz = "qux"',
      '',
    ].join('\n');
    const newBlock = buildTomlTable('mcp_servers.codegraph', {
      command: 'codegraph',
      args: ['serve', '--mcp'],
    });
    const { content, action } = upsertTomlTable(existing, 'mcp_servers.codegraph', newBlock);
    expect(action).toBe('replaced');
    expect(content).toContain('[other_table]');
    expect(content).toContain('foo = "bar"');
    expect(content).toContain('[zzz]');
    expect(content).toContain('baz = "qux"');
    expect(content).toContain('command = "codegraph"');
    expect(content).not.toContain('old-codegraph');
  });

  it('removeTomlTable strips the block and preserves siblings', () => {
    const existing = [
      '[other_table]',
      'foo = "bar"',
      '',
      '[mcp_servers.codegraph]',
      'command = "codegraph"',
      'args = ["serve"]',
    ].join('\n');
    const { content, action } = removeTomlTable(existing, 'mcp_servers.codegraph');
    expect(action).toBe('removed');
    expect(content).toContain('[other_table]');
    expect(content).toContain('foo = "bar"');
    expect(content).not.toContain('mcp_servers.codegraph');
  });

  it('removeTomlTable on missing table returns not-found, no content change', () => {
    const existing = '[other]\nfoo = "bar"\n';
    const { content, action } = removeTomlTable(existing, 'mcp_servers.codegraph');
    expect(action).toBe('not-found');
    expect(content).toBe(existing);
  });

  it('upsert preserves an array-of-tables sibling [[foo]]', () => {
    const existing = [
      '[[foo]]',
      'name = "a"',
      '',
      '[[foo]]',
      'name = "b"',
      '',
    ].join('\n');
    const block = buildTomlTable('mcp_servers.codegraph', { command: 'codegraph', args: ['serve'] });
    const { content } = upsertTomlTable(existing, 'mcp_servers.codegraph', block);
    expect(content.match(/\[\[foo\]\]/g)?.length).toBe(2);
    expect(content).toContain('[mcp_servers.codegraph]');
  });

  it('replacing or removing a block preserves following array tables', () => {
    const sibling = '[[other_agents]]\nname = "keep"\n';
    const existing = '[mcp_servers.codegraph]\ncommand = "old"\n\n' + sibling;
    const block = buildTomlTable('mcp_servers.codegraph', { command: 'new' });

    const replaced = upsertTomlTable(existing, 'mcp_servers.codegraph', block);
    expect(replaced.action).toBe('replaced');
    expect(replaced.content).toContain(sibling);
    expect(replaced.content).not.toContain('command = "old"');

    const removed = removeTomlTable(existing, 'mcp_servers.codegraph');
    expect(removed.action).toBe('removed');
    expect(removed.content).toBe(sibling);
  });

  it('keeps real siblings when a managed value spans several lines', () => {
    const header = 'mcp_servers.codegraph';
    const sibling = '  [[other_agents."name]with#characters"]] # untouched\r\nname = "keep"\r\n';
    const block = buildTomlTable(header, { command: 'new' });
    for (const lines of [
      ['matrix = [', '  [[1, 2], [3, 4]],', ']'],
      ["notes = '''", '[[literal]]', "'''"],
      ['notes = """', '[ordinary]', '[[array]]', '"""'],
    ]) {
      const existing = '[' + header + ']\r\n' + lines.join('\r\n') + '\r\n\r\n' + sibling;
      expect(upsertTomlTable(existing, header, block)).toEqual({
        content: block + '\n\n' + sibling, action: 'replaced',
      });
      expect(removeTomlTable(existing, header)).toEqual({ content: sibling, action: 'removed' });
    }
  });

  it('does not mistake a matching line in a sibling value for the managed table', () => {
    const header = 'mcp_servers.codegraph';
    const prefix = '[other]\nnotes = """\n[mcp_servers.codegraph]\n[[other_agents]]\n"""\n';
    const block = buildTomlTable(header, { command: 'new' });
    expect(removeTomlTable(prefix, header)).toEqual({ content: prefix, action: 'not-found' });
    expect(upsertTomlTable(prefix, header, block)).toEqual({
      content: prefix.trimEnd() + '\n\n' + block + '\n', action: 'inserted',
    });
    expect(removeTomlTable(prefix + '\n[' + header + ']\ncommand = "old"\n', header).content.trimEnd()).toBe(prefix.trimEnd());
  });
});
