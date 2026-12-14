#!/usr/bin/env node
import chalk from 'chalk'
import path from 'path'
import { sum } from '../src/index.js'

const arg = process.argv[2]
if (!arg) {
  console.error(`usage: ${path.basename(process.argv[1])} LIST`)
  process.exit(2)
}
try {
  console.log(sum(arg))
} catch (e) {
  console.error(chalk.red(`error: ${e.message}`))
  process.exit(1)
}
