import { Link } from 'react-router-dom'

const rupees = (value) => `₹${Number(value).toFixed(2)}`

// Lets a customer put their referral wallet money towards this order.
export default function WalletRedeem({ wallet, orderTotal, applied, busy, onChange }) {
  if (!wallet) return null
  const balance = Math.max(0, Number(wallet.balance) || 0)
  const redeemable = Math.min(balance, Number(orderTotal) || 0)
  if (balance <= 0) return wallet.spending_enabled ? <div className="wallet-redeem"><div><strong>Referral wallet: ₹0.00</strong><small><Link className="text-link" to="/referrals">Invite friends</Link> to earn money you can redeem here.</small></div></div> : null
  if (!wallet.spending_enabled) return <div className="wallet-redeem"><div><strong>Referral wallet: {rupees(balance)}</strong><small>The store is not accepting wallet payments right now. Your money stays in your wallet.</small></div></div>
  return <div className={`wallet-redeem${applied ? ' is-applied' : ''}`} role="group" aria-label="Referral wallet">
    <div role="status"><strong>{applied ? `${rupees(redeemable)} redeemed` : `Referral wallet: ${rupees(balance)}`}</strong>
      <small>{applied ? (balance > redeemable ? `${rupees(balance - redeemable)} stays in your wallet.` : 'Taken off what you pay on delivery.') : 'Use your referral earnings on this order.'}</small></div>
    <button type="button" className={`button ${applied ? 'secondary' : 'primary'}`} disabled={busy} onClick={() => onChange(!applied)}>{applied ? 'Remove' : `Redeem ${rupees(redeemable)}`}</button>
  </div>
}
