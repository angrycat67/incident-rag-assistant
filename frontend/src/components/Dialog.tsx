import { useEffect, useRef, type ReactNode } from 'react'
import { X } from 'lucide-react'

export function Dialog({ title, onClose, children, wide = false }: {
  title: string; onClose: () => void; children: ReactNode; wide?: boolean;
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const element = dialog.current!
    element.showModal()
    return () => element.close()
  }, [])
  return <dialog ref={dialog} className={'dialog' + (wide ? ' wide' : '')}
    aria-label={title} onCancel={event => { event.preventDefault(); onClose() }}
    onClick={e => { if (e.target === e.currentTarget) onClose() }}>
    <div className="dialog-body">
      <header className="dialog-head"><h2>{title}</h2>
        <button type="button" aria-label="Close dialog" className="icon-button" onClick={onClose}><X size={19}/></button>
      </header>
      {children}
    </div>
  </dialog>
}
