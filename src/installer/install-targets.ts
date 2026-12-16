/**
 * Per-target install loop, split out of installer's index.ts to stay within
 * the file-size gate.
 */

import { tildify } from './installer-flow';
import type { AgentTarget, Location } from './targets/types';

/**
 * Install every target, continuing past failures. Returns how many targets
 * failed or were skipped because they do not support `location`.
 */
export function installTargets(
  clack: typeof import('@clack/prompts'),
  targets: AgentTarget[],
  location: Location,
  autoAllow: boolean,
): number {
  let failedTargets = 0;
  for (const target of targets) {
    if (!target.supportsLocation(location)) {
      failedTargets++;
      clack.log.warn(
        `${target.displayName}: skipped — does not support --location=${location}.`,
      );
      continue;
    }
    let result;
    try {
      result = target.install(location, { autoAllow });
    } catch (err) {
      // A corrupt existing config (JsonParseError) or any other write
      // failure for one target must not abort the whole install run —
      // report it and keep configuring the remaining targets.
      const msg = err instanceof Error ? err.message : String(err);
      clack.log.error(`${target.displayName}: ${msg}`);
      failedTargets++;
      continue;
    }
    for (const file of result.files) {
      const verb = file.action === 'unchanged'
        ? 'Unchanged'
        : file.action === 'created' ? 'Created' : 'Updated';
      clack.log.success(`${target.displayName}: ${verb} ${tildify(file.path)}`);
    }
    for (const note of result.notes ?? []) {
      clack.log.info(`${target.displayName}: ${note}`);
    }
  }
  return failedTargets;
}
