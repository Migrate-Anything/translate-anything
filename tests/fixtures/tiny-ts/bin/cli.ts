#!/usr/bin/env node
import pc from 'picocolors'
import * as path from 'node:path'
import { sum } from '../src/index.js'

const arg = process.argv[2]
if (!arg) {
  console.error(`usage: ${path.basename(process.argv[1])} LIST`)
  process.exit(2)
}
try {
  console.log(sum(arg))
} catch (e) {
  console.error(pc.red(`error: ${(e as Error).message}`))
  process.exit(1)
}
