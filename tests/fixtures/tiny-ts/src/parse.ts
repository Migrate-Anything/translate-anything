export type Numbers = number[]

// Reads a comma-separated list of numbers; a bad item throws.
export function parse(list: string): Numbers {
  return list.split(',').map((item) => {
    const v = Number(item)
    if (item.trim() === '' || Number.isNaN(v)) throw new TypeError(`bad number: ${item}`)
    return v
  })
}
