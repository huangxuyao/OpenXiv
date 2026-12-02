import { readerError } from '../i18n/reader'
import { useI18n, type MessageKey } from '../i18n'
import { memo, useCallback, useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState } from 'react'
import type { ReactNode, Ref } from 'react'
import { getDocument, GlobalWorkerOptions, type PDFDocumentProxy } from 'pdfjs-dist'
import { Check, Highlighter, Languages, MessageSquareQuote, Presentation, ScanLine, X } from 'lucide-react'
import { errorMessage, json, paperPath, request } from '../api/client'
import type { Attachment, Crop, Highlight, TranslationRequest } from '../types'
import PdfPage from './PdfPage'
import { clamp, selectedParts, type Box, type Point, type TextPart } from './pdfGeometry'
import './pdf.css'

GlobalWorkerOptions.workerSrc = new URL('pdfjs-dist/build/pdf.worker.min.mjs', import.meta.url).toString()

export interface PdfReaderHandle { scrollToPage(page: number): void; captureZoomPosition(): void }
interface Props {
  ref?: Ref<PdfReaderHandle>
  paperId: string
  pageCount: number
  highlights: Highlight[]
  crops: Crop[]
  zoom: number
  zoomActive: boolean
  onPinch: (factor: number) => void
  dark: boolean
  cropMode: boolean
  onPage: (page: number) => void
  onHighlight: (mark: Highlight) => void
  onCrop: (crop: Crop) => void
  onAttach: (attachment: Attachment, prompt?: MessageKey) => void
  onTranslate: (request: TranslationRequest) => void
}
type Menu = ({ type: 'quote'; text: string; parts: TextPart[] } | { type: 'crop'; crop: Crop }) & { anchor: Point }
const noHighlights: Highlight[] = []
const noCrops: Crop[] = []

function byPage<T extends { page: number }>(items: T[]): Map<number, T[]> {
  const index = new Map<number, T[]>()
  for (const item of items) {
    const group = index.get(item.page)
    if (group) group.push(item)
    else index.set(item.page, [item])
  }
  return index
}

function sheetIndexAt(pages: HTMLCollection, line: number) {
  let low = 0
  let high = pages.length - 1
  while (low < high) {
    const mid = Math.ceil((low + high) / 2)
    if ((pages[mid] as HTMLElement).offsetTop <= line) low = mid
    else high = mid - 1
  }
  return low
}

function FloatingPanel({ anchor, className, children, label }: { anchor: Point; className: string; children: ReactNode; label: string }) {
  const panel = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const element = panel.current!
    const parent = element.parentElement!
    const place = () => {
      element.style.left = clamp(anchor.x, parent.clientWidth - element.offsetWidth - 8) + 'px'
      element.style.top = clamp(anchor.y, parent.clientHeight - element.offsetHeight - 8) + 'px'
    }
    place()
    const observer = new ResizeObserver(place)
    observer.observe(element)
    observer.observe(parent)
    return () => observer.disconnect()
  }, [anchor])
  return <div ref={panel} className={'pdf-floating ' + className} role="region" aria-label={label}>{children}</div>
}

function ReaderSession({ ref, paperId, pageCount, highlights, crops, zoom, zoomActive, onPinch, dark, cropMode, onPage, onHighlight, onCrop, onAttach, onTranslate }: Props) {
  const { locale, t } = useI18n()
  const frame = useRef<HTMLDivElement>(null)
  const scroller = useRef<HTMLDivElement>(null)
  const stack = useRef<HTMLDivElement>(null)
  const [documentState, setDocumentState] = useState<{ pdf: PDFDocumentProxy; ratio: number } | null>(null)
  const [loadError, setLoadError] = useState('')
  const [retry, setRetry] = useState(0)
  const [active, setActive] = useState<Set<number>>(() => new Set([1]))
  const [width, setWidth] = useState(0)
  const [menu, setMenu] = useState<Menu | null>(null)
  const [notice, setNotice] = useState('')
  const [saving, setSaving] = useState(false)
  const mutation = useRef(false)
  const menuVersion = useRef(0)
  const pendingPage = useRef<number | null>(null)
  const resumeJump = useRef<() => void>(() => {})
  const observedPage = useRef(0)
  const pageCallback = useRef(onPage)
  pageCallback.current = onPage
  const onPageHighlights = useMemo(() => byPage(highlights), [highlights])
  const onPageCrops = useMemo(() => byPage(crops), [crops])

  useEffect(() => {
    setLoadError('')
    const assetRoot = new URL('/pdf-assets/', window.location.href).href
    const task = getDocument({
      disableAutoFetch: true, disableStream: false, rangeChunkSize: 65536,
      url: paperPath(paperId, '/pdf'), cMapUrl: assetRoot + 'cmaps/', cMapPacked: true,
      standardFontDataUrl: assetRoot + 'standard_fonts/', wasmUrl: assetRoot + 'wasm/', iccUrl: assetRoot + 'iccs/',
    })
    let disposed = false
    task.promise.then(async pdf => {
      const first = await pdf.getPage(1)
      const viewport = first.getViewport({ scale: 1 })
      if (!disposed) setDocumentState({ pdf, ratio: viewport.height / viewport.width })
    }).catch(error => { if (!disposed) setLoadError(errorMessage(error)) })
    return () => { disposed = true; void task.destroy().catch(() => {}) }
  }, [paperId, retry])

  useLayoutEffect(() => {
    const viewport = scroller.current!
    const measure = () => {
      if (!viewport.clientWidth) return
      setWidth(Math.max(1, viewport.clientWidth - 32))
      resumeJump.current()
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(viewport)
    return () => observer.disconnect()
  }, [])
  const dismissMenu = useCallback(() => {
    menuVersion.current++
    setMenu(null)
  }, [])

  useEffect(() => {
    const outside = (e: PointerEvent) => {
      if (!(e.target as Element).closest('.pdf-floating')) dismissMenu()
    }
    const escape = (e: KeyboardEvent) => {
      if (e.key === 'Escape') dismissMenu()
    }
    document.addEventListener('pointerdown', outside)
    document.addEventListener('keydown', escape)
    return () => { document.removeEventListener('pointerdown', outside); document.removeEventListener('keydown', escape) }
  }, [dismissMenu])

  const localAnchor = useCallback((point: Point) => {
    const bounds = frame.current!.getBoundingClientRect()
    return { x: point.x - bounds.left, y: point.y - bounds.top + 8 }
  }, [])
  useEffect(() => {
    if (cropMode) { dismissMenu(); return }
    let timer: ReturnType<typeof setTimeout>
    let dragging = false
    const sample = () => {
      const selection = window.getSelection()
      if (!selection || dragging || !scroller.current) return
      const parts = selectedParts(scroller.current, selection)
      if (!parts.length) return
      const last = parts[parts.length - 1]
      const sheet = stack.current?.children[last.page - 1]?.getBoundingClientRect()
      if (!sheet) return
      const rect = last.rects[last.rects.length - 1]
      const anchor = localAnchor({ x: sheet.left + rect.x * sheet.width, y: sheet.top + (rect.y + rect.height) * sheet.height })
      setMenu({ type: 'quote', parts, text: parts.map(part => part.text).join('\n\n'), anchor })
    }
    const changed = () => { clearTimeout(timer); timer = setTimeout(sample, 100) }
    const down = (e: PointerEvent) => {
      dragging = !!scroller.current?.contains(e.target as Node)
      if (!dragging) clearTimeout(timer)
    }
    const up = () => { if (dragging) { dragging = false; changed() } }
    document.addEventListener('selectionchange', changed)
    document.addEventListener('pointerdown', down)
    document.addEventListener('pointerup', up)
    document.addEventListener('pointercancel', up)
    return () => {
      clearTimeout(timer)
      document.removeEventListener('selectionchange', changed)
      document.removeEventListener('pointerdown', down)
      document.removeEventListener('pointerup', up)
      document.removeEventListener('pointercancel', up)
    }
  }, [localAnchor, cropMode, dismissMenu])

  useEffect(() => {
    if (!documentState) return
    const viewport = scroller.current!
    const pages = stack.current!
    let hidden = false
    const observer = new IntersectionObserver(entries => {
      // Keep the current canvases when the overview or mobile chat hides the viewport.
      if (!viewport.clientWidth || !viewport.clientHeight) { hidden = true; return }
      const resumed = hidden
      hidden = false
      setActive(previous => {
        const next = resumed ? new Set<number>() : new Set(previous)
        for (const entry of entries) {
          const n = Number((entry.target as HTMLElement).dataset.pdfPage)
          if (entry.isIntersecting) next.add(n)
          else next.delete(n)
        }
        return next.size === previous.size && [...next].every(page => previous.has(page)) ? previous : next
      })
    }, { root: viewport, rootMargin: '650px 0px' })
    for (const element of pages.children) observer.observe(element)
    let raf = 0
    const track = () => {
      if (!viewport.clientHeight || !viewport.clientWidth) return
      const line = viewport.scrollTop + viewport.clientHeight * 0.35
      let page = sheetIndexAt(pages.children, line) + 1
      if (viewport.scrollTop > 0 && viewport.scrollTop + viewport.clientHeight >= viewport.scrollHeight - 2) page = pages.children.length
      if (page !== observedPage.current) { observedPage.current = page; pageCallback.current(page) }
    }
    const schedule = () => { cancelAnimationFrame(raf); raf = requestAnimationFrame(track) }
    const scroll = () => { dismissMenu(); schedule() }
    viewport.addEventListener('scroll', scroll, { passive: true })
    const sizes = new ResizeObserver(schedule)
    sizes.observe(viewport)
    sizes.observe(pages)
    schedule()
    return () => { observer.disconnect(); sizes.disconnect(); cancelAnimationFrame(raf); viewport.removeEventListener('scroll', scroll) }
  }, [documentState, dismissMenu])

  const jump = useCallback((page: number) => {
    if (!Number.isFinite(page)) return
    pendingPage.current = Math.round(page)
    const pages = stack.current
    const viewport = scroller.current
    if (!viewport?.clientWidth || !pages?.children.length || !width) return
    // A citation can arrive during a hidden-to-visible transition before React
    // commits the new fit width. The layout effect retries against the final slots.
    if (Math.abs(width - Math.max(1, viewport.clientWidth - 32)) > 0.5) return
    const index = clamp(pendingPage.current - 1, pages.children.length - 1)
    const sheet = pages.children[index] as HTMLElement
    pendingPage.current = null
    sheet.animate([{ outlineColor: 'var(--accent)', outlineWidth: '3px' }, { outlineColor: 'transparent', outlineWidth: '1px' }],
      { duration: 1600, easing: 'ease-out' })
    viewport.scrollTo({ top: sheet.offsetTop - 12, behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth' })
  }, [width])
  resumeJump.current = () => { if (pendingPage.current !== null) jump(pendingPage.current) }
  const zoomPosition = useRef<{ x: number; y: number; sheet?: HTMLElement; fraction: number } | null>(null)
  const captureZoomPosition = useCallback(() => {
    const viewport = scroller.current
    if (!viewport || !stack.current) return
    const x = viewport.scrollLeft / Math.max(1, viewport.scrollWidth - viewport.clientWidth)
    const y = viewport.scrollTop / Math.max(1, viewport.scrollHeight - viewport.clientHeight)
    // Anchor a point on the current sheet so fixed inter-page gaps do not accumulate drift.
    const line = viewport.scrollTop + y * viewport.clientHeight
    const pages = stack.current.children
    const sheet = pages[sheetIndexAt(pages, line)] as HTMLElement | undefined
    zoomPosition.current = { x, y, sheet, fraction: sheet ? (line - sheet.offsetTop) / sheet.offsetHeight : 0 }
  }, [])
  useImperativeHandle(ref, () => ({ scrollToPage: jump, captureZoomPosition }), [jump, captureZoomPosition])
  useLayoutEffect(() => {
    const position = zoomPosition.current
    const viewport = scroller.current
    if (!position || !viewport) return
    zoomPosition.current = null
    const { x, y, sheet, fraction } = position
    viewport.scrollLeft = x * (viewport.scrollWidth - viewport.clientWidth)
    viewport.scrollTop = sheet && fraction >= 0 && fraction <= 1
      ? sheet.offsetTop + fraction * sheet.offsetHeight - y * viewport.clientHeight
      : y * (viewport.scrollHeight - viewport.clientHeight)
  }, [zoom])

  useEffect(() => {
    const viewport = scroller.current
    if (!viewport || !zoomActive) return
    const wheel = (event: WheelEvent) => {
      if (!event.ctrlKey || document.querySelector("dialog[open], [aria-modal=true]")) return
      event.preventDefault()
      const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? viewport.clientHeight : 1
      onPinch(Math.exp(-event.deltaY * unit * 0.01))
    }
    viewport.addEventListener('wheel', wheel, { passive: false })
    return () => viewport.removeEventListener('wheel', wheel)
  }, [zoomActive, onPinch])
  useLayoutEffect(() => { if (pendingPage.current !== null) jump(pendingPage.current) }, [jump, documentState])

  const existing = useCallback((crop: Crop, point: Point) => setMenu({ type: 'crop', crop, anchor: localAnchor(point) }), [localAnchor])
  const capture = useCallback(async (page: number, bbox: Box, png: string, point: Point) => {
    const version = ++menuVersion.current
    const anchor = localAnchor(point)
    setNotice('')
    try {
      const crop = await request<Crop>(paperPath(paperId, '/crops'), json('POST', { page, bbox, image_base64: png }))
      onCrop(crop)
      if (version === menuVersion.current) setMenu({ type: 'crop', crop, anchor })
    } catch (error) { setNotice(errorMessage(error)) }
  }, [paperId, localAnchor, onCrop])

  async function saveSelection() {
    if (!menu || mutation.current) return
    mutation.current = true
    setSaving(true)
    setNotice('')
    try {
      if (menu.type === 'quote') {
        for (const [index, part] of menu.parts.entries()) {
          try {
            const mark = await request<Highlight>(paperPath(paperId, '/highlights'), json('POST', part))
            onHighlight(mark)
          } catch (error) {
            // Keep only unsaved pages for retry if a multi-page highlight is interrupted.
            setMenu({ ...menu, parts: menu.parts.slice(index) })
            throw error
          }
        }
      } else {
        const crop = await request<Crop>(paperPath(paperId, '/crops/' + menu.crop.id), json('PATCH', { is_ppt_clip: true }))
        onCrop(crop)
      }
      dismissMenu()
      window.getSelection()?.removeAllRanges()
    } catch (error) { setNotice(errorMessage(error)) }
    finally { mutation.current = false; setSaving(false) }
  }
  function attachment(source: Menu): Attachment {
    return source.type === 'crop' ? { crop_id: source.crop.id } : { quote_text: source.text, quote_page: source.parts[0].page }
  }
  function translate(source: Menu) {
    onTranslate(source.type === 'crop'
      ? { crop_id: source.crop.id, page: source.crop.page }
      : { text: source.text, page: source.parts[0].page })
    dismissMenu()
    window.getSelection()?.removeAllRanges()
  }
  function attach(source: Attachment, prompt?: MessageKey) {
    onAttach(source, prompt)
    dismissMenu()
    window.getSelection()?.removeAllRanges()
  }

  return <div className={'pdf-reader' + (dark ? ' pdf-dark' : '')} ref={frame}>
    <div className="pdf-scroll" ref={scroller} tabIndex={0} aria-label={t('reader.pdfArea')}>
      {!documentState && <div className="pdf-loading" role={loadError ? 'alert' : 'status'}>
        {loadError ? <><span>{t('reader.pdfLoadError', { detail: readerError(loadError, locale) })}</span><button className="btn" onClick={() => setRetry(n => n + 1)}>{t('reader.reload')}</button></> : t(pageCount === 1 ? 'reader.pdfLoadingSingle' : 'reader.pdfLoading', { count: pageCount })}
      </div>}
      {documentState && <div className="pdf-stack" ref={stack}>
        {Array.from({ length: documentState.pdf.numPages }, (_, i) => <PdfPage key={i} pdf={documentState.pdf} page={i + 1}
          width={width * zoom} defaultRatio={documentState.ratio} active={active.has(i + 1)} cropMode={cropMode}
          crops={onPageCrops.get(i + 1) || noCrops} highlights={onPageHighlights.get(i + 1) || noHighlights}
          onCapture={capture} onExisting={existing} onError={setNotice} />)}
      </div>}
    </div>
    {menu && <FloatingPanel className="pdf-actions" label={menu.type === 'quote' ? t('reader.selectionActions') : t('reader.captureActions')} anchor={menu.anchor}>
      <div onMouseDown={e => e.preventDefault()}>
        <button onClick={() => translate(menu)}><Languages size={14} />{menu.type === 'quote' ? t('reader.translate') : t('reader.translateImage')}</button>
        <button onClick={() => attach(attachment(menu), menu.type === 'crop' ? 'reader.explainImagePrompt' : undefined)}>
          {menu.type === 'quote' ? <MessageSquareQuote size={14} /> : <ScanLine size={14} />}{menu.type === 'quote' ? t('reader.askSelection') : t('reader.explainImage')}
        </button>
        <button disabled={saving || (menu.type === 'crop' && menu.crop.is_ppt_clip)} onClick={() => void saveSelection()}>
          {menu.type === 'quote' ? <Highlighter size={14} /> : menu.crop.is_ppt_clip ? <Check size={14} /> : <Presentation size={14} />}
          {saving ? t('reader.saving') : menu.type === 'quote' ? t('reader.highlight') : menu.crop.is_ppt_clip ? t('reader.clipSaved') : t('reader.markClip')}
        </button>
      </div>
    </FloatingPanel>}
    {notice && <div className="pdf-notice notice" role="alert">{readerError(notice, locale)}<button className="icon-btn" aria-label={t('reader.dismiss')} onClick={() => setNotice('')}><X size={14} /></button></div>}
  </div>
}

export default memo(function PdfReader(props: Props) {
  return <ReaderSession key={props.paperId} {...props} />
})
