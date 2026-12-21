import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it } from 'vitest'
import WalletRedeem from './WalletRedeem'

const render = (wallet, props = {}) => renderToStaticMarkup(<MemoryRouter><WalletRedeem wallet={wallet} orderTotal={500} applied={false} onChange={() => {}} {...props} /></MemoryRouter>)

describe('WalletRedeem', () => {
  it('offers the whole balance when the order costs more', () => expect(render({ balance: '120.00', spending_enabled: true })).toContain('Redeem ₹120.00'))
  it('never offers more than the order total', () => expect(render({ balance: '700.00', spending_enabled: true })).toContain('Redeem ₹500.00'))
  it('shows what was redeemed, what is left, and a way to undo it', () => {
    const html = render({ balance: '700.00', spending_enabled: true }, { applied: true })
    expect(html).toContain('₹500.00 redeemed'); expect(html).toContain('₹200.00 stays in your wallet'); expect(html).toContain('Remove')
  })
  it('offers no redeem button with an empty wallet or when the store has it switched off', () => {
    expect(render({ balance: '0.00', spending_enabled: true })).not.toContain('<button')
    expect(render({ balance: '120.00', spending_enabled: false })).not.toContain('<button')
    expect(render(null)).toBe('')
  })
})
