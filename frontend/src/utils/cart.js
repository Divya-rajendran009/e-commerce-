export function normalizeCart(value) {
  if (!Array.isArray(value)) return []
  return value.flatMap((item) => {
    if (!item || typeof item !== 'object' || item.id == null) return []
    const price = Number(item.price)
    const quantity = Number(item.quantity)
    const stock = item.stock == null ? null : Number(item.stock)
    if (!Number.isFinite(price) || !Number.isInteger(quantity) || quantity < 1) return []
    if (stock !== null && (!Number.isInteger(stock) || stock < 0)) return []
    return [{
      ...item,
      price,
      quantity: Math.min(quantity, 99),
      ...(stock === null ? {} : { stock }),
    }]
  })
}

export function readSavedCart(storageValue) {
  try {
    return normalizeCart(JSON.parse(storageValue || '[]'))
  } catch {
    return []
  }
}

export function wholesaleTier(product) {
  const price = Number(product?.price)
  const wholesale = product?.wholesale_price == null ? NaN : Number(product.wholesale_price)
  const minQuantity = Number(product?.wholesale_min_quantity)
  if (!Number.isFinite(price) || !Number.isFinite(wholesale) || !Number.isInteger(minQuantity) || minQuantity < 2 || wholesale >= price) return null
  return { price: wholesale, minQuantity, saving: price - wholesale }
}

export function unitPrice(product, quantity = product.quantity) {
  const tier = wholesaleTier(product)
  return tier && quantity >= tier.minQuantity ? tier.price : Number(product.price)
}

export const lineTotal = (item) => unitPrice(item) * item.quantity

// The higher price to compare against, by the same rule the server uses for orders and invoices.
// A sample MRP is never used: that would claim a false saving.
export function listPrice(product, quantity = product.quantity || 1) {
  const paid = unitPrice(product, quantity)
  const mrp = Number(product.mrp)
  if (product.mrp && !product.mrp_is_sample && mrp >= paid) return { amount: mrp, isMrp: true }
  const regular = [Number(product.regular_price), Number(product.price)].find((amount) => amount > paid)
  return regular ? { amount: regular, isMrp: false } : null
}

export const listTotal = (items) => items.reduce((sum, item) => sum + (listPrice(item)?.amount ?? unitPrice(item)) * item.quantity, 0)
