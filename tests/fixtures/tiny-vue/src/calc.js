// Adds the numbers in a comma-separated list ("1,2,3" -> 6); a bad item throws.
export function sum(list) {
  return list.split(',').reduce((total, item) => {
    const v = Number(item)
    if (item.trim() === '' || Number.isNaN(v)) throw new TypeError(`bad number: ${item}`)
    return total + v
  }, 0)
}
