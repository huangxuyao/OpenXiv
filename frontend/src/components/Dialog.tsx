import { useEffect, useId, useRef, type ReactNode } from 'react'
import { X } from 'lucide-react'
import { useI18n } from '../i18n'
import './modals.css'

interface DialogProps {
  title: string
  onClose: () => void
  children: ReactNode
  footer?: ReactNode
  drawer?: boolean
  locked?: boolean
}

export default function Dialog({ title, onClose, children, footer, drawer, locked }: DialogProps) {
  const { t } = useI18n()
  const ref = useRef<HTMLDialogElement>(null)
  const titleId = useId()

  useEffect(() => {
    const dialog = ref.current!
    const opener = document.activeElement
    dialog.showModal()
    return () => {
      dialog.close()
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus({ preventScroll: true })
    }
  }, [])

  return (
    <dialog
      ref={ref}
      className={drawer ? 'ps-dialog ps-drawer' : 'ps-dialog'}
      aria-labelledby={titleId}
      onCancel={event => {
        event.preventDefault()
        if (!locked) onClose()
      }}
      onClick={event => {
        if (locked || event.target !== ref.current) return
        const bounds = event.currentTarget.getBoundingClientRect()
        if (event.clientX < bounds.left || event.clientX > bounds.right ||
            event.clientY < bounds.top || event.clientY > bounds.bottom) onClose()
      }}
    >
      <header className="ps-dialog-heading">
        <h2 id={titleId}>{title}</h2>
        <button type="button" className="icon-btn" aria-label={t('settings.close')} disabled={locked} onClick={onClose}>
          <X size={18} />
        </button>
      </header>
      <div className="ps-dialog-body">{children}</div>
      {footer && <footer className="ps-dialog-footer">{footer}</footer>}
    </dialog>
  )
}
