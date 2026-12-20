import { ArrowLeft, KeyRound, Leaf, MessageSquareText } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams, useLocation } from 'react-router-dom'
import api, { errorMessage } from '../services/api'
import { useAuth } from '../context/AuthContext'
import { hasAdminAccess } from '../utils/adminAccess'

const safeDestination = (state) => typeof state?.from === 'string' && state.from.startsWith('/') && !state.from.startsWith('//') ? state.from : null

// Where to go after signing in: new customers see the welcome steps first.
export function afterSignIn(user, destination) {
  if (user && user.onboarding_completed === false) return ['/welcome', { replace: true, state: { from: destination || '/' } }]
  return [destination || (hasAdminAccess(user) ? '/admin' : '/account'), { replace: true }]
}

export function Login() {
  const [params] = useSearchParams()
  const [mode, setMode] = useState('otp')
  const [otpAvailable, setOtpAvailable] = useState(true)
  const [form, setForm] = useState({ phone: '', password: '' })
  const [step, setStep] = useState('phone')
  const [code, setCode] = useState('')
  const [devCode, setDevCode] = useState('')
  const [resendIn, setResendIn] = useState(0)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const { acceptSession } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const destination = safeDestination(location.state)
  const referral = (params.get('ref') || '').toUpperCase()

  // Until an SMS provider is connected, open straight in password mode.
  useEffect(() => {
    let active = true
    api.get('/auth/otp/status/').then(({ data }) => {
      if (active && data?.available === false) { setOtpAvailable(false); setMode('password') }
    }).catch(() => {})
    return () => { active = false }
  }, [])

  useEffect(() => {
    if (resendIn <= 0) return undefined
    const timer = setTimeout(() => setResendIn(value => value - 1), 1000)
    return () => clearTimeout(timer)
  }, [resendIn])

  // Android Chrome can read the code from the SMS and fill it in for the shopper.
  useEffect(() => {
    if (step !== 'code' || !('OTPCredential' in window)) return undefined
    const controller = new AbortController()
    navigator.credentials.get({ otp: { transport: ['sms'] }, signal: controller.signal })
      .then(credential => { if (credential?.code) setCode(credential.code) }).catch(() => {})
    return () => controller.abort()
  }, [step])

  const finish = (data) => { acceptSession(data); navigate(...afterSignIn(data.user, destination)) }

  const sendCode = async (event) => {
    event?.preventDefault(); setError(''); setNotice(''); setBusy(true)
    try {
      const { data } = await api.post('/auth/otp/request/', { phone: form.phone })
      setStep('code'); setCode(''); setNotice(data.detail); setDevCode(data.dev_code || ''); setResendIn(data.resend_in || 30)
    } catch (e) {
      setError(errorMessage(e))
      const wait = Number(e?.response?.headers?.['retry-after'])
      if (e?.response?.status === 429 && wait > 0 && wait < 120) { setStep('code'); setResendIn(wait) }
    } finally { setBusy(false) }
  }

  const verify = async (event) => {
    event.preventDefault(); setError(''); setBusy(true)
    try {
      const { data } = await api.post('/auth/otp/verify/', { phone: form.phone, code, ...(referral ? { referral_code: referral } : {}) })
      finish(data)
    } catch (e) { setError(errorMessage(e)) } finally { setBusy(false) }
  }

  const passwordLogin = async (event) => {
    event.preventDefault(); setError(''); setBusy(true)
    try { const { data } = await api.post('/auth/login/', form); finish(data) }
    catch (e) { setError(errorMessage(e)) } finally { setBusy(false) }
  }

  const switchMode = (next) => { setMode(next); setStep('phone'); setError(''); setNotice('') }

  if (mode === 'password') {
    return <AuthFrame title="Welcome back" intro="Sign in with your mobile number and password."><form onSubmit={passwordLogin} className="form-stack"><Field label="Mobile number" type="tel" inputMode="tel" autoComplete="tel" required value={form.phone} onChange={(value) => setForm({ ...form, phone: value })} /><Field label="Password" type="password" autoComplete="current-password" required value={form.password} onChange={(value) => setForm({ ...form, password: value })} />{error && <div className="notice error">{error}</div>}<button className="button primary full" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button></form>{otpAvailable && <button type="button" className="text-button otp-switch" onClick={() => switchMode('otp')}><MessageSquareText size={16} /> Sign in with an SMS code instead</button>}<p className="auth-switch">New to Pandiyan Stores? <Link to="/register" state={location.state}>Create an account</Link></p></AuthFrame>
  }

  return <AuthFrame title={step === 'code' ? 'Enter your code' : 'Sign in or sign up'} intro={step === 'code' ? `We sent a 6-digit code to +91 ${form.phone.replace(/\D/g, '').slice(-10)}.` : 'Enter your mobile number. We will send you a one-time code — no password needed.'}>
    {step === 'phone'
      ? <form onSubmit={sendCode} className="form-stack">
        <label className="field"><span>Mobile number</span><span className="phone-input"><b>+91</b><input type="tel" inputMode="numeric" autoComplete="tel-national" required autoFocus maxLength={14} placeholder="10-digit mobile number" value={form.phone} onChange={(event) => setForm({ ...form, phone: event.target.value.replace(/[^\d\s+-]/g, '') })} /></span></label>
        {referral && <p className="otp-hint">Referral code {referral} will be applied if this is a new account.</p>}
        {error && <div className="notice error">{error}</div>}
        <button className="button primary full" disabled={busy}>{busy ? 'Sending code…' : 'Get code'}</button>
      </form>
      : <form onSubmit={verify} className="form-stack">
        <label className="field"><span>6-digit code</span><input className="otp-input" type="text" inputMode="numeric" autoComplete="one-time-code" pattern="\d{6}" maxLength={6} required autoFocus value={code} onChange={(event) => setCode(event.target.value.replace(/\D/g, '').slice(0, 6))} /></label>
        {notice && !error && <p className="otp-hint" role="status">{notice}</p>}
        {devCode && <p className="otp-hint dev">Development mode: no SMS is sent. Your code is <b>{devCode}</b>.</p>}
        {error && <div className="notice error">{error}</div>}
        <button className="button primary full" disabled={busy || code.length !== 6}>{busy ? 'Checking…' : 'Verify and continue'}</button>
        <div className="otp-actions"><button type="button" className="text-button" onClick={() => { setStep('phone'); setError('') }}>Change number</button><button type="button" className="text-button" disabled={busy || resendIn > 0} onClick={sendCode}>{resendIn > 0 ? `Resend code in ${resendIn}s` : 'Resend code'}</button></div>
      </form>}
    <button type="button" className="text-button otp-switch" onClick={() => switchMode('password')}><KeyRound size={16} /> Use password instead</button>
    <p className="auth-terms">By continuing you agree to our <Link to="/terms-and-conditions">Terms</Link> and <Link to="/privacy-policy">Privacy Policy</Link>.</p>
  </AuthFrame>
}

export function Register() {
  const [params] = useSearchParams()
  const [form, setForm] = useState({ full_name: '', email: '', phone: '', password: '', confirm_password: '', referral_code: params.get('ref') || '', reseller_code: params.get('reseller') || '' })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const { acceptSession } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  const destination = typeof location.state?.from === 'string' && location.state.from.startsWith('/') && !location.state.from.startsWith('//') ? location.state.from : null
  const submit = async (event) => {
    event.preventDefault(); setError(''); setBusy(true)
    try { const { email, ...rest } = form; const { data } = await api.post('/auth/register/', email.trim() ? form : rest); acceptSession(data); navigate(...afterSignIn(data.user, destination)) }
    catch (e) { setError(errorMessage(e)) } finally { setBusy(false) }
  }
  return <AuthFrame title="Join our table" intro="Create your account and make everyday shopping easier."><form onSubmit={submit} className="form-stack"><Field label="Full name" required value={form.full_name} onChange={(value) => setForm({ ...form, full_name: value })} /><Field label="Mobile number" type="tel" inputMode="tel" autoComplete="tel" required value={form.phone} onChange={(value) => setForm({ ...form, phone: value })} /><Field label="Email address (optional)" type="email" autoComplete="email" value={form.email} onChange={(value) => setForm({ ...form, email: value })} /><Field label="Password" type="password" required minLength="8" value={form.password} onChange={(value) => setForm({ ...form, password: value })} /><Field label="Confirm password" type="password" required value={form.confirm_password} onChange={(value) => setForm({ ...form, confirm_password: value })} /><Field label="Referral code (optional)" value={form.referral_code} onChange={(value) => setForm({ ...form, referral_code: value.toUpperCase() })} /><Field label="Reseller code (optional)" value={form.reseller_code} onChange={(value) => setForm({ ...form, reseller_code: value.toUpperCase() })} />{error && <div className="notice error">{error}</div>}<button className="button primary full" disabled={busy}>{busy ? 'Creating account…' : 'Create account'}</button></form><p className="auth-switch">Already have an account? <Link to="/login" state={location.state}>Sign in</Link></p></AuthFrame>
}

function Field({ label, onChange, ...props }) {
  return <label className="field"><span>{label}</span><input {...props} onChange={(event) => onChange(event.target.value)} /></label>
}

function AuthFrame({ title, intro, children }) {
  return <section className="auth-page"><div className="auth-card"><Link to="/" className="auth-brand"><span className="brand-mark"><Leaf size={21} /></span> Pandiyan Stores</Link><span className="eyebrow">FRESHNESS, EVERY DAY</span><h1>{title}</h1><p>{intro}</p>{children}<Link to="/" className="text-link auth-back"><ArrowLeft size={15} /> Back to home</Link></div></section>
}
