import { describe, expect, it } from 'vitest'
import { sum } from '../src/index.js'
import { parse } from '../src/parse.js'

// not an import: "import x from 'not-a-package'"
const note = `import y from 'also-not-a-package'`

describe('sum', () => {
  it('sums a list', () => {
    expect(sum('1,2,3')).toBe(6)
  })

  it('throws on a bad number', () => {
    expect(() => parse('1,x')).toThrow(TypeError)
    expect(note).toContain('import')
  })
})
