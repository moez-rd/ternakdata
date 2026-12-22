const IDENTIFIER = /^[A-Za-z_][A-Za-z0-9_]*$/

/** Whether `text` is a SQL identifier, as the API takes for a namespace. */
export function isIdentifier(text: string): boolean {
  return IDENTIFIER.test(text) && text.length <= 63
}

/** A name for SQL from a title: "Shop DB" becomes "shop_db". */
export function identifierOf(title: string): string {
  const name = title.toLowerCase().replace(/[^a-z0-9_]+/g, '_').replace(/^_+|_+$/g, '')
  return (/^[0-9]/.test(name) ? `_${name}` : name).slice(0, 63)
}

/** `title`, or if another object has it, with the first free number after it. */
export function freeName(title: string, taken: readonly string[]): string {
  const used = new Set(taken.map((name) => name.toLowerCase()))
  let name = title
  for (let number = 2; used.has(name.toLowerCase()); number++) {
    name = `${title} ${number}`
  }
  return name
}
