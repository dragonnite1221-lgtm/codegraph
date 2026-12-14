/**
 * Vue/Nuxt resolver constants, route extraction, and helpers split out of
 * vue.ts to keep it within the 200-line limit. No behavior change.
 */

import { Node } from '../../types';
import { ResolutionContext, FrameworkExtractionResult } from '../types';

export function extractVueRoutes(filePath: string): FrameworkExtractionResult {
    const nodes: Node[] = [];
    const now = Date.now();

    // Normalize to forward slashes
    const normalized = filePath.replace(/\\/g, '/');

    // Detect Nuxt page routes (pages/ directory)
    const pagesIndex = normalized.indexOf('/pages/');
    const pagesStart = normalized.startsWith('pages/') ? 'pages/'.length
      : pagesIndex === -1 ? -1 : pagesIndex + '/pages/'.length;
    if (pagesStart !== -1 && normalized.endsWith('.vue')) {
      const routePath = filePathToNuxtRoute(normalized, pagesStart);
      if (routePath !== null) {
        nodes.push({
          id: `route:${filePath}:${routePath}:1`,
          kind: 'route',
          name: routePath,
          qualifiedName: `${filePath}::route:${routePath}`,
          filePath,
          startLine: 1,
          endLine: 1,
          startColumn: 0,
          endColumn: 0,
          language: 'vue',
          updatedAt: now,
        });
      }
    }

    // Detect Nuxt API routes (server/api/ directory)
    const apiIndex = normalized.indexOf('/server/api/');
    if (apiIndex !== -1) {
      const afterApi = normalized.substring(apiIndex + '/server/api/'.length);
      const routeName = afterApi
        .replace(/\.[^/.]+$/, '') // Remove extension
        .replace(/\/index$/, ''); // index -> parent path
      const apiRoute = '/api/' + routeName;

      nodes.push({
        id: `route:${filePath}:${apiRoute}:1`,
        kind: 'route',
        name: apiRoute,
        qualifiedName: `${filePath}::route:${apiRoute}`,
        filePath,
        startLine: 1,
        endLine: 1,
        startColumn: 0,
        endColumn: 0,
        language: normalized.endsWith('.vue') ? 'vue' : 'typescript',
        updatedAt: now,
      });
    }

    // Detect Nuxt middleware (middleware/ directory)
    const middlewareIndex = normalized.indexOf('/middleware/');
    if (middlewareIndex !== -1) {
      const afterMiddleware = normalized.substring(middlewareIndex + '/middleware/'.length);
      const middlewareName = afterMiddleware.replace(/\.[^/.]+$/, '');

      nodes.push({
        id: `middleware:${filePath}:${middlewareName}:1`,
        kind: 'function',
        name: middlewareName,
        qualifiedName: `${filePath}::middleware:${middlewareName}`,
        filePath,
        startLine: 1,
        endLine: 1,
        startColumn: 0,
        endColumn: 0,
        language: normalized.endsWith('.vue') ? 'vue' : 'typescript',
        updatedAt: now,
      });
    }

    return { nodes, references: [] };
}

/**
 * Check if string is PascalCase
 */
export function isPascalCase(str: string): boolean {
  return /^[A-Z][a-zA-Z0-9]*$/.test(str);
}

/**
 * Resolve a Vue component reference to its .vue file
 */
export function resolveComponent(
  name: string,
  fromFile: string,
  context: ResolutionContext
): string | null {
  const allFiles = context.getAllFiles();
  const vueFiles = allFiles.filter((f) => f.endsWith('.vue'));

  // Check for exact name match (Button -> Button.vue)
  for (const file of vueFiles) {
    const fileName = file.split(/[/\\]/).pop() || '';
    const componentName = fileName.replace(/\.vue$/, '');
    if (componentName === name) {
      const nodes = context.getNodesInFile(file);
      const component = nodes.find((n) => n.kind === 'component' && n.name === name);
      if (component) {
        return component.id;
      }
    }
  }

  // Check same directory first for better specificity
  const fromDir = fromFile.substring(0, fromFile.lastIndexOf('/'));
  for (const file of vueFiles) {
    if (file.startsWith(fromDir)) {
      const fileName = file.split(/[/\\]/).pop() || '';
      const componentName = fileName.replace(/\.vue$/, '');
      if (componentName === name) {
        const nodes = context.getNodesInFile(file);
        const component = nodes.find((n) => n.kind === 'component');
        if (component) {
          return component.id;
        }
      }
    }
  }

  return null;
}

/**
 * Convert a file path to a Nuxt route path
 */
export function filePathToNuxtRoute(normalized: string, afterPagesStart: number): string | null {
  const afterPages = normalized.substring(afterPagesStart);

  // Remove the .vue extension
  const withoutExt = afterPages.replace(/\.vue$/, '');

  // Remove /index suffix (index.vue -> parent route)
  const withoutIndex = withoutExt === 'index' ? '' : withoutExt.replace(/\/index$/, '');

  // Convert Nuxt param syntax [param] to :param
  let route = '/' + withoutIndex
    .replace(/\[\.\.\.([^\]]+)\]/g, '*$1')  // [...slug] -> *slug (catch-all)
    .replace(/\[{2}([^\]]+)\]{2}/g, ':$1?') // [[optional]] -> :optional?
    .replace(/\[([^\]]+)\]/g, ':$1');        // [param] -> :param

  if (route === '/') return '/';
  // Remove trailing slash
  return route.replace(/\/$/, '');
}
