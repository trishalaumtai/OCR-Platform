/**
 * A random id (32 hex characters). `crypto.randomUUID()` exists only in secure contexts (HTTPS or
 * localhost): on the plain-HTTP tailnet site it is undefined, and calling it threw, so chosen batch
 * files were silently dropped. `crypto.getRandomValues` works everywhere.
 */
export function randomId(): string {
  return typeof crypto.randomUUID === 'function'
    ? crypto.randomUUID()
    : Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) =>
        b.toString(16).padStart(2, '0'),
      ).join('')
}
