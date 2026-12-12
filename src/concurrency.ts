/**
 * Concurrency, batching, and memory utilities
 *
 * Cross-process/file locking, in-process mutex, bounded batch processing,
 * chunked file reads, debounce/throttle, and memory estimation/monitoring.
 * Split out of utils.ts to keep these runtime primitives in one place.
 */

/**
 * Process items in batches to manage memory
 *
 * @param items - Array of items to process
 * @param batchSize - Number of items per batch
 * @param processor - Function to process each item
 * @param onBatchComplete - Optional callback after each batch
 * @returns Array of results
 */
export async function processInBatches<T, R>(
  items: T[],
  batchSize: number,
  processor: (item: T, index: number) => Promise<R>,
  onBatchComplete?: (completed: number, total: number) => void
): Promise<R[]> {
  const results: R[] = [];

  for (let i = 0; i < items.length; i += batchSize) {
    const batch = items.slice(i, Math.min(i + batchSize, items.length));
    const batchResults = await Promise.all(
      batch.map((item, idx) => processor(item, i + idx))
    );
    results.push(...batchResults);

    if (onBatchComplete) {
      onBatchComplete(Math.min(i + batchSize, items.length), items.length);
    }

    // Allow GC between batches
    if (global.gc) {
      global.gc();
    }
  }

  return results;
}


export { FileLock } from './concurrency-filelock';
export {
  Mutex,
  readFileInChunks,
  debounce,
  throttle,
} from './concurrency-mutex';
export { estimateSize, MemoryMonitor } from './concurrency-mem';
