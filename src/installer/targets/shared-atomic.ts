/**
 * Atomic file writes for installer targets (split from `shared.ts` to keep
 * that module under the 200-line limit; re-exported from there).
 */

import * as fs from 'fs';
import * as path from 'path';
import { randomBytes } from 'crypto';

/**
 * Write a file atomically: write to an exclusive `<path>.tmp.<pid>.<random>`,
 * then rename.
 *
 * Prevents corruption if the process crashes mid-write. The temp
 * file is cleaned up on rename failure.
 */
export function atomicWriteFileSync(filePath: string, content: string): void {
  const dir = path.dirname(filePath);
  if (!fs.existsSync(dir)) {
    fs.mkdirSync(dir, { recursive: true });
  }
  // Unpredictable suffix: a leftover temp file from a crashed run with the
  // same pid (common in containers) must not make every later write fail.
  const tmpPath = filePath + '.tmp.' + process.pid + '.' + randomBytes(6).toString('hex');
  const mode = fs.existsSync(filePath) ? fs.statSync(filePath).mode & 0o777 : 0o600;
  let fd: number | undefined;
  let created = false;
  try {
    fd = fs.openSync(tmpPath, 'wx', mode);
    created = true;
    fs.fchmodSync(fd, mode); // open() applies the umask; keep the exact mode
    fs.writeFileSync(fd, content);
    fs.closeSync(fd);
    fd = undefined;
    fs.renameSync(tmpPath, filePath);
  } catch (err) {
    if (fd !== undefined) try { fs.closeSync(fd); } catch { /* ignore */ }
    if (created) try { fs.unlinkSync(tmpPath); } catch { /* ignore */ }
    throw err;
  }
}
