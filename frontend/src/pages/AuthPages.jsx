import { ArrowLeft, Eye, EyeOff, Leaf } from 'lucide-react'
import { useState } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import api, { errorMessage } from '../services/api'
import { useAuth } from '../context/AuthContext'
import { hasAdminAccess } from '../utils/adminAccess'
import { deletionContact } from './DeleteAccount'

const safeDestination = (state) => typeof state?.from === 'string' && state.from.startsWith('/') && !state.from.startsWith('//') ? state.from : null

// Where to go after signing in: new customers see the welcome steps first.
export function afterSignIn(user, destination) {
  if (user && user.onboarding_completed === false) return ['/welcome', { replace: true, state: { from: destination || '/' } }]
  return [destination || (hasAdminAccess(user) ? '/admin' : '/account'), { replace: true }]
}

function useSignIn(endpoint) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const { acceptSession } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const signIn = async (event, payload) => {
    event.preventDefault(); setError(''); setBusy(true)
    try {
      const { data } = await api.post(endpoint, payload)
      acceptSession(data); navigate(...afterSignIn(data.user, safeDestination(location.state)))
    } catch (e) { setError(errorMessage(e)) } finally { setBusy(false) }
  }
  return { signIn, error, busy, location }
}

// Everyone signs in here with a mobile number and password: customers, staff and delivery partners.
export function Login() {
  const [form, setForm] = useState({ phone: '', password: '' })
  const { signIn, error, busy, location } = useSignIn('/auth/login/')
  return <AuthFrame title="Welcome back" intro="Sign in with your mobile number and password.">
    <form onSubmit={(event) => signIn(event, form)} className="form-stack">
      <PhoneField value={form.phone} onChange={(value) => setForm({ ...form, phone: value })} />
      <PasswordField autoComplete="current-password" value={form.password} onChange={(value) => setForm({ ...form, password: value })} />
      {error && <div className="notice error" role="alert">{error}</div>}
      <button className="button primary full" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
    </form>
    <p className="auth-switch">New to Pandiyan Stores? <Link to="/register" state={location.state}>Create an account</Link></p>
    <p className="auth-switch">Forgot your password? Call the store on <a href={`tel:${deletionContact.phone}`}>{deletionContact.phone}</a></p>
  </AuthFrame>
}

// New customers: a mobile number and any password. Name and optional email come next, in the welcome steps.
export function Register() {
  const [params] = useSearchParams()
  const [form, setForm] = useState({ phone: '', password: '' })
  const [referral, setReferral] = useState((params.get('ref') || '').toUpperCase())
  const [reseller, setReseller] = useState((params.get('reseller') || '').toUpperCase())
  const [showCodes, setShowCodes] = useState(Boolean(referral || reseller))
  const { signIn, error, busy, location } = useSignIn('/auth/register/')
  const submit = (event) => signIn(event, { ...form, ...(referral.trim() ? { referral_code: referral.trim() } : {}), ...(reseller.trim() ? { reseller_code: reseller.trim() } : {}) })

  return <AuthFrame title="Create your account" intro="Just your mobile number and a password you'll remember.">
    <form onSubmit={submit} className="form-stack">
      <PhoneField value={form.phone} onChange={(value) => setForm({ ...form, phone: value })} />
      <PasswordField autoComplete="new-password" value={form.password} onChange={(value) => setForm({ ...form, password: value })} />
      {showCodes
        ? <><Field label="Referral code (optional)" autoCapitalize="characters" maxLength={8} value={referral} onChange={(value) => setReferral(value.toUpperCase())} />
          {(reseller || params.get('reseller')) && <Field label="Reseller code (optional)" autoCapitalize="characters" maxLength={14} value={reseller} onChange={(value) => setReseller(value.toUpperCase())} />}</>
        : <button type="button" className="text-button" onClick={() => setShowCodes(true)}>Have a referral code?</button>}
      {error && <div className="notice error" role="alert">{error}</div>}
      <button className="button primary full" disabled={busy}>{busy ? 'Creating account…' : 'Create account'}</button>
    </form>
    <p className="auth-terms">By continuing you agree to our <Link to="/terms-and-conditions">Terms</Link> and <Link to="/privacy-policy">Privacy Policy</Link>.</p>
    <p className="auth-switch">Already have an account? <Link to="/login" state={location.state}>Sign in</Link></p>
  </AuthFrame>
}

function PasswordField({ value, onChange, autoComplete }) {
  const [visible, setVisible] = useState(false)
  return <div className="field"><label htmlFor="auth-password">Password</label><span className="phone-input password-input"><input id="auth-password" type={visible ? 'text' : 'password'} autoComplete={autoComplete} autoCapitalize="none" spellCheck={false} required value={value} onChange={(event) => onChange(event.target.value)} /><button type="button" aria-pressed={visible} aria-label={visible ? 'Hide password' : 'Show password'} onClick={() => setVisible(!visible)}>{visible ? <EyeOff size={19} /> : <Eye size={19} />}</button></span></div>
}

function PhoneField({ value, onChange }) {
  return <label className="field"><span>Mobile number</span><span className="phone-input"><b>+91</b><input type="tel" inputMode="numeric" autoComplete="tel-national" required autoFocus maxLength={16} placeholder="10-digit mobile number" value={value} onChange={(event) => onChange(event.target.value.replace(/[^\d\s+-]/g, ''))} /></span></label>
}

function Field({ label, onChange, ...props }) {
  return <label className="field"><span>{label}</span><input {...props} onChange={(event) => onChange(event.target.value)} /></label>
}

function AuthFrame({ title, intro, children }) {
  return <section className="auth-page"><div className="auth-card"><Link to="/" className="auth-brand"><span className="brand-mark"><Leaf size={21} /></span> Pandiyan Stores</Link><span className="eyebrow">FRESHNESS, EVERY DAY</span><h1>{title}</h1><p>{intro}</p>{children}<Link to="/" className="text-link auth-back"><ArrowLeft size={15} /> Back to home</Link></div></section>
}
