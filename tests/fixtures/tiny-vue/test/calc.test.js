import { describe, expect, it } from 'vitest'
import { sum } from '../src/calc.js'

describe('sum', () => {
  it('sums a list', () => {
    expect(sum('1,2,3')).toBe(6)
  })

  it('throws on a bad number', () => {
    expect(() => sum('1,x')).toThrow(TypeError)
  })
})
