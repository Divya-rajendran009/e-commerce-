import { describe, expect, it } from 'vitest'
import { listPrice, listTotal, normalizeCart, readSavedCart } from './cart'

describe('saved cart normalization', () => {
  it('returns an empty cart for malformed or unexpected stored values', () => {
    expect(readSavedCart('{bad json')).toEqual([])
    expect(readSavedCart('{"id": 1}')).toEqual([])
    expect(readSavedCart('null')).toEqual([])
  })

  it('drops invalid entries and normalizes usable persisted items', () => {
    expect(normalizeCart([
      { id: 3, name: 'Rice', price: '120.5', quantity: '2', stock: '5' },
      { id: 4, price: 'not-a-price', quantity: 1 },
      { id: 5, price: '10', quantity: 0 },
      null,
    ])).toEqual([
      { id: 3, name: 'Rice', price: 120.5, quantity: 2, stock: 5 },
    ])
  })

  it('caps persisted quantities at the cart limit', () => {
    expect(normalizeCart([{ id: 1, price: 10, quantity: 120 }])[0].quantity).toBe(99)
  })
})

describe('wholesale pricing', () => {
  const product = { price: 100, wholesale_price: '80.00', wholesale_min_quantity: 10 }
  it('switches to the wholesale rate at the minimum quantity', async () => {
    const { unitPrice, lineTotal } = await import('./cart')
    expect(unitPrice(product, 9)).toBe(100)
    expect(unitPrice(product, 10)).toBe(80)
    expect(lineTotal({ ...product, quantity: 10 })).toBe(800)
  })
  it('ignores incomplete or invalid tiers', async () => {
    const { wholesaleTier } = await import('./cart')
    expect(wholesaleTier({ price: 100, wholesale_price: '80.00', wholesale_min_quantity: null })).toBeNull()
    expect(wholesaleTier({ price: 100, wholesale_price: '120.00', wholesale_min_quantity: 5 })).toBeNull()
    expect(wholesaleTier({ price: 100, wholesale_price: null, wholesale_min_quantity: 5 })).toBeNull()
  })
})

describe('MRP comparison', () => {
  // Same cases as the server: backend/apps/orders/test_savings.py
  it.each([
    [{ price: 150, mrp: '160' }, 1, { amount: 160, isMrp: true }],
    [{ price: 150, mrp: '150' }, 1, { amount: 150, isMrp: true }],
    [{ price: 150, mrp: '160', mrp_is_sample: true }, 1, null],
    [{ price: 150, mrp: '200', mrp_is_sample: true, regular_price: '170' }, 1, { amount: 170, isMrp: false }],
    [{ price: 150, regular_price: '140' }, 1, null],
    [{ price: 150, mrp: null, regular_price: null }, 1, null],
    [{ price: 150, wholesale_price: '120', wholesale_min_quantity: 5 }, 5, { amount: 150, isMrp: false }],
    [{ price: 150, mrp: '160', wholesale_price: '120', wholesale_min_quantity: 5 }, 5, { amount: 160, isMrp: true }],
  ])('%j x %i', (product, quantity, expected) => expect(listPrice(product, quantity)).toEqual(expected))

  it('adds up the basket, using the selling price where there is no genuine MRP', () => {
    expect(listTotal([{ price: 150, mrp: '195', quantity: 4 }, { price: 100, mrp: '500', mrp_is_sample: true, quantity: 1 }, { price: 90, regular_price: '100', quantity: 5 }])).toBe(1380)
  })
})
