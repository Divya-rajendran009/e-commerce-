import { Check, Plus, Search, ShoppingBasket, Undo2, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { useCart } from '../context/CartContext'
import api, { errorMessage } from '../services/api'
import { money } from './StorefrontTools'
import { productImageSource } from '../utils/catalogueArtwork'

// Reads a photo of a handwritten shopping list on the server, then adds every
// confidently matched product to the cart. Less certain matches are offered as
// suggestions, and the shopper can remove any added item or undo the whole scan.
export default function ListScanDialog({ file, onClose, onViewCart }) {
  const dialog = useRef(null)
  const cart = useCart()
  const [preview, setPreview] = useState('')
  const [phase, setPhase] = useState('reading')
  const [error, setError] = useState('')
  const [rows, setRows] = useState([])

  useEffect(() => {
    dialog.current?.showModal()
    const url = URL.createObjectURL(file)
    setPreview(url)
    return () => URL.revokeObjectURL(url)
  }, [file])

  useEffect(() => {
    const controller = new AbortController()
    const body = new FormData()
    body.append('image', file)
    setPhase('reading'); setError('')
    api.post('/list-scan/', body, { signal: controller.signal, timeout: 120000 }).then(({ data }) => {
      if (controller.signal.aborted) return
      const next = data.items.map((item, index) => ({ ...item, key: index, added: false }))
      for (const row of next) {
        if (row.status === 'matched' && row.product?.in_stock) { cart.add(row.product, row.quantity); row.added = true }
      }
      setRows(next); setPhase('done')
    }).catch(e => {
      if (controller.signal.aborted) return
      setError(e?.code === 'ECONNABORTED' ? 'Reading your list took too long. Please try again with a clearer photo.' : errorMessage(e)); setPhase('error')
    })
    return () => controller.abort()
    // The cart is read only when the result arrives; re-running for cart changes would rescan.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [file])

  const takeOut = (row) => {
    const inCart = cart.items.find(item => item.id === row.product.id)?.quantity || 0
    cart.setQuantity(row.product.id, Math.max(0, inCart - row.quantity))
  }
  const update = (key, change) => setRows(current => current.map(row => row.key === key ? { ...row, ...change } : row))
  const remove = (row) => { takeOut(row); update(row.key, { added: false, status: row.status === 'matched' ? 'removed' : row.status }) }
  const addSuggestion = (row) => { cart.add(row.product, row.quantity); update(row.key, { added: true }) }
  const undoAll = () => { rows.filter(row => row.added).forEach(takeOut); onClose() }

  const added = rows.filter(row => row.added)
  const suggested = rows.filter(row => !row.added && row.status === 'suggested' && row.product)
  const missing = rows.filter(row => !row.added && (row.status === 'not_found' || (row.status === 'suggested' && !row.product)))
  const removed = rows.filter(row => row.status === 'removed')

  return <dialog ref={dialog} className="list-scan-dialog" aria-labelledby="list-scan-title" onClose={onClose} onCancel={onClose}>
    <div className="list-scan-body">
      <div className="list-scan-head">
        <div><h2 id="list-scan-title">{phase === 'done' ? (added.length ? `Added ${added.length} ${added.length === 1 ? 'item' : 'items'} to your cart` : 'Your list') : 'Your shopping list'}</h2><p>{phase === 'done' ? 'Check the items below. You can remove anything that isn’t right.' : 'We read your handwriting and find each item in our store.'}</p></div>
        <button type="button" className="dialog-close" aria-label="Close" onClick={() => dialog.current?.close()}><X size={20} /></button>
      </div>
      <div className="list-scan-content" aria-live="polite">
        {phase === 'reading' && <div className="list-scan-status" role="status">{preview && <img src={preview} alt="Your shopping list" />}<span className="scan-spinner" aria-hidden="true" /><strong>Reading your list…</strong><small>This usually takes 10–30 seconds.</small></div>}
        {phase === 'error' && <div className="list-scan-status">{preview && <img src={preview} alt="Your shopping list" />}<div className="notice error">{error}</div></div>}
        {phase === 'done' && <>
          {added.length > 0 && <section className="list-scan-group"><h3>Added to cart</h3>{added.map(row => <ScanRow key={row.key} row={row} action={<button type="button" className="scan-remove" aria-label={`Remove ${row.product.name} from cart`} onClick={() => remove(row)}><X size={18} /></button>} />)}</section>}
          {suggested.length > 0 && <section className="list-scan-group"><h3>Did you mean?</h3>{suggested.map(row => <ScanRow key={row.key} row={row} action={<button type="button" className="scan-action primary" onClick={() => addSuggestion(row)}><Plus size={14} /> Add</button>} />)}</section>}
          {missing.length > 0 && <section className="list-scan-group"><h3>Not found in store</h3>{missing.map(row => <div className="list-scan-row" key={row.key}><div className="scan-text"><strong>{row.written_text || row.item_name}</strong><small>{row.item_name && row.item_name !== row.written_text ? row.item_name : 'We couldn’t match this item.'}</small></div><Link className="scan-action" to={`/products?search=${encodeURIComponent(row.item_name || row.written_text)}`} onClick={() => dialog.current?.close()}><Search size={14} /> Search</Link></div>)}</section>}
          {removed.length > 0 && <section className="list-scan-group"><h3>Removed</h3>{removed.map(row => <ScanRow key={row.key} row={row} action={<button type="button" className="scan-action" onClick={() => { addSuggestion(row); update(row.key, { status: 'matched' }) }}>Add back</button>} />)}</section>}
          {!rows.length && <p className="otp-hint">No items were found on this list.</p>}
        </>}
      </div>
      <div className="list-scan-foot">
        {phase === 'done' && added.length > 0
          ? <><button type="button" className="button secondary" onClick={undoAll}><Undo2 size={16} /> Undo all</button><button type="button" className="button primary" onClick={() => { dialog.current?.close(); onViewCart?.() }}><ShoppingBasket size={16} /> View cart</button></>
          : <button type="button" className="button secondary" onClick={() => dialog.current?.close()}>{phase === 'reading' ? 'Cancel' : 'Close'}</button>}
      </div>
    </div>
  </dialog>
}

function ScanRow({ row, action }) {
  const { product } = row
  const image = productImageSource(product)
  const showPack = product.pack_size && !product.name.toLowerCase().includes(product.pack_size.toLowerCase())
  return <div className="list-scan-row">
    {image ? <img src={image} alt="" /> : <span className="scan-tick" aria-hidden="true"><Check size={18} /></span>}
    <div className="scan-text"><strong>{product.name}{showPack ? ` · ${product.pack_size}` : ''}</strong><small>From your list: “{row.written_text}”{row.quantity_text ? ` (${row.quantity_text})` : ''} · {money(product.price)} each</small></div>
    <span className="scan-qty">× {row.quantity}</span>
    {action}
  </div>
}
