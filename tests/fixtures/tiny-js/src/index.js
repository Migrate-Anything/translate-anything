import { readFileSync } from 'node:fs'
import { parse } from './parse.ts'

// Adds the numbers in a comma-separated list ("1,2,3" -> 6).
export function sum(list) {
  return parse(list).reduce((a, b) => a + b, 0)
}

export function sumFile(path) {
  return sum(readFileSync(path, 'utf8').trim())
}
