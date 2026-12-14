import { readFileSync } from 'node:fs'
import { parse, type Numbers } from './parse.js'

// Adds the numbers in a comma-separated list ("1,2,3" -> 6).
export function sum(list: string): number {
  const xs: Numbers = parse(list)
  return xs.reduce((a, b) => a + b, 0)
}

export function sumFile(path: string): number {
  return sum(readFileSync(path, 'utf8').trim())
}
