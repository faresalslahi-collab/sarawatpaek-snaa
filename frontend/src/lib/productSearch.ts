export function normalize(value: string) {
  return value.trim().toLowerCase()
    .replace(/[٠-٩۰-۹]/g, digit => String(digit.charCodeAt(0) & 15))
    .replace(/[أإآ]/g, "ا").replace(/[ـً-ْ]/g, "")
}

export function matchesProduct(item: {item_name: string; item_code?: string; barcodes?: string[]}, query: string) {
  const words = normalize(query).split(/\s+/)
  const fields = [item.item_name, item.item_code || "", ...(item.barcodes || [])].map(normalize)
  return words.every(word => fields.some(field => field.includes(word)))
}

export function scanProduct<T extends {item_code?:string;barcodes?:string[]}>(items:T[], input:string) {
  const code=normalize(input)
  if (!code) return
  const matches=items.filter(p=>[p.item_code,...(p.barcodes||[])].some(x=>x && normalize(x)===code))
  return matches.length===1 ? matches[0] : undefined
}
