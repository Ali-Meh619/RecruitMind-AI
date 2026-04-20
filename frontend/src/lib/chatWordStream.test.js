import { describe, expect, it } from 'vitest'

import { refillWordTokenQueue } from './chatWordStream'

describe('refillWordTokenQueue', () => {
  it('emits word + whitespace tokens and holds incomplete trailing word until flush', () => {
    const q = []
    let buf = ''
    buf = refillWordTokenQueue('Hello world', q, false)
    expect(q).toEqual(['Hello '])
    expect(buf).toBe('world')
    buf = refillWordTokenQueue(buf, q, true)
    expect(q).toEqual(['Hello ', 'world'])
    expect(buf).toBe('')
  })

  it('preserves newlines in tokens', () => {
    const q = []
    const buf = refillWordTokenQueue('a\n\nb ', q, false)
    expect(q.length).toBeGreaterThan(0)
    expect(buf).toBe('')
  })
})
