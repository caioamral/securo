/**
 * `Promise.all(items.map(fn))` with at most `limit` calls running at once, the
 * results in the order of `items`. The budget page asks six heavy months; all at once they
 * take every database connection of a small host and the other screens wait.
 */
export async function mapWithLimit<T, R>(items: T[], limit: number, fn: (item: T, index: number) => Promise<R>): Promise<R[]> {
  const results = new Array<R>(items.length)
  let next = 0
  const worker = async () => {
    while (next < items.length) {
      const index = next++
      results[index] = await fn(items[index], index)
    }
  }
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, worker))
  return results
}
