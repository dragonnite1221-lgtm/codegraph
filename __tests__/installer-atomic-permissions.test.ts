import { expect, it } from 'vitest';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import { atomicWriteFileSync } from '../src/installer/targets/shared';

it('preserves private config permissions and ignores a preexisting temp path', () => {
  if (process.platform === 'win32') return;
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'codegraph-config-'));
  try {
    const config = path.join(dir, 'config.json');
    fs.writeFileSync(config, 'old');
    fs.chmodSync(config, 0o600);
    atomicWriteFileSync(config, 'new');
    expect(fs.statSync(config).mode & 0o777).toBe(0o600);
    expect(fs.readFileSync(config, 'utf8')).toBe('new');

    const victim = path.join(dir, 'victim');
    fs.writeFileSync(victim, 'keep');
    const planted = config + '.tmp.' + process.pid;
    fs.symlinkSync(victim, planted);
    atomicWriteFileSync(config, 'overwrite');
    expect(fs.readFileSync(victim, 'utf8')).toBe('keep');
    expect(fs.lstatSync(planted).isSymbolicLink()).toBe(true);
    expect(fs.readFileSync(config, 'utf8')).toBe('overwrite');
    expect(fs.statSync(config).mode & 0o777).toBe(0o600);
    expect(fs.readdirSync(dir).sort()).toEqual(['config.json', path.basename(planted), 'victim']);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

it('keeps group/other-writable modes that the umask would strip', () => {
  if (process.platform === 'win32') return;
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'codegraph-config-'));
  try {
    const config = path.join(dir, 'config.json');
    fs.writeFileSync(config, 'old');
    fs.chmodSync(config, 0o666);
    atomicWriteFileSync(config, 'new');
    expect(fs.statSync(config).mode & 0o777).toBe(0o666);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});
