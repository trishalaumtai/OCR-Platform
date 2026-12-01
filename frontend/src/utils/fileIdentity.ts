const ids = new WeakMap<File, number>()
let next = 1

/** A stable number per File object, used as a React key so per-file state resets on a new file. */
export function fileId(file: File): number {
  let id = ids.get(file)
  if (id === undefined) {
    id = next++
    ids.set(file, id)
  }
  return id
}
