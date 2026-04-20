/**
 * Incrementally splits streaming text into tokens (word + following whitespace, or a whitespace run).
 * A trailing word with no following whitespace stays in the buffer until forceFlush (stream ended).
 *
 * @param {string} buffer
 * @param {string[]} queue — mutated; tokens appended here
 * @param {boolean} forceFlush — when true, emit the last word even without a delimiter
 * @returns {string} remaining buffer
 */
export function refillWordTokenQueue(buffer, queue, forceFlush) {
  let buf = buffer
  while (buf.length > 0) {
    const leadWs = buf.match(/^\s+/)
    if (leadWs) {
      queue.push(leadWs[0])
      buf = buf.slice(leadWs[0].length)
      continue
    }
    const wm = buf.match(/^(\S+)/)
    if (!wm) break
    const word = wm[1]
    const rest = buf.slice(word.length)
    const trail = rest.match(/^(\s+)/)
    if (trail) {
      queue.push(word + trail[1])
      buf = rest.slice(trail[1].length)
      continue
    }
    if (forceFlush) {
      queue.push(word)
      buf = rest
      continue
    }
    break
  }
  return buf
}
