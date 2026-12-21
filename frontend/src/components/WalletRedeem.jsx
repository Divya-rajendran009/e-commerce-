import { Link } from 'react-router-dom'
import { expiryDate } from '../utils/wallet'

const rupees = (value) => `₹${Number(value).toFixed(2)}`

// Lets a customer put their referral wallet money towards this order.
export default function WalletRedeem({ wallet, orderTotal, applied, busy, onChange }) {
  if (!wallet) return null
  const balance = Math.max(0, Number(wallet.balance) || 0)
  const total = Number(orderTotal) || 0
  const minimum = Number(wallet.min_order_amount) || 0
  const redeemable = Math.min(balance, total)
  const heading = <strong>Referral wallet: {rupees(balance)}</strong>
  const expiry = wallet.next_expiry && <small>{rupees(wallet.next_expiry.amount)} expires on {expiryDate(wallet.next_expiry.expires_at)}.</small>
  if (balance <= 0) return wallet.spending_enabled ? <div className="wallet-redeem"><div>{heading}<small><Link className="text-link" to="/referrals">Invite friends</Link> to earn money you can redeem here.</small></div></div> : null
  if (!wallet.spending_enabled) return <div className="wallet-redeem"><div>{heading}<small>The store is not accepting wallet payments right now.</small>{expiry}</div></div>
  if (total < minimum) return <div className="wallet-redeem"><div role="status">{heading}<small>You can redeem this on orders of {rupees(minimum)} or more. Add {rupees(minimum - total)} more to use it.</small>{expiry}</div></div>
  return <div className={`wallet-redeem${applied ? ' is-applied' : ''}`} role="group" aria-label="Referral wallet">
    <div role="status">{applied ? <strong>{rupees(redeemable)} redeemed</strong> : heading}
      <small>{applied ? (balance > redeemable ? `${rupees(balance - redeemable)} stays in your wallet.` : 'Taken off what you pay on delivery.') : 'Use your referral earnings on this order.'}</small>{!applied && expiry}</div>
    <button type="button" className={`button ${applied ? 'secondary' : 'primary'}`} disabled={busy} onClick={() => onChange(!applied)}>{applied ? 'Remove' : `Redeem ${rupees(redeemable)}`}</button>
  </div>
}
