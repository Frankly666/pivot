import { Suspense, useEffect, useState } from 'react'
import { createPortal } from 'react-dom'
import { CircleCheck } from 'lucide-react'
import { views, type RailEntry } from './plugins'

export function RailActions() {
  const [current, setCurrent] = useState<RailEntry>()
  const [notice, setNotice] = useState('')
  useEffect(() => {
    if (!notice) return
    const timer = window.setTimeout(() => setNotice(''), 3000)
    return () => window.clearTimeout(timer)
  }, [notice])
  const Panel = current?.mount
  return <>
    {views.rail.map(entry => <button key={entry.id} type="button" className="mc-rail__icon mc-rail__action"
      data-action-id={entry.id} aria-label={entry.title} aria-haspopup="dialog"
      onClick={() => { setNotice(''); setCurrent(entry) }}>
      <entry.icon size={18} strokeWidth={1.8} />
      <span aria-hidden>{entry.title}</span>
    </button>)}
    {Panel && createPortal(<Suspense fallback={null}>
      <Panel close={message => { setCurrent(undefined); setNotice(message || '') }} />
    </Suspense>, document.body)}
    {notice && createPortal(<div className="mc-rail__notice" role="status"><CircleCheck size={17} />{notice}</div>, document.body)}
  </>
}
