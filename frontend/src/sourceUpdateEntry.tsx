import { createRoot } from 'react-dom/client'
import { SourceUpdateAction } from './features/shell/SourceUpdateAction'

// U3 bad-prerelease fixture: deliberate syntax error so source_update_stage
// _build() fails before any candidate checkout may be activated or served.
const u3BrokenBuild = (

// Optional sidecar; wait for the existing rail without modifying the app bootstrap.
const app = document.getElementById('root')
if (app) {
  const start = () => {
    if (!app.querySelector('.mc-rail__footer')) return
    observer.disconnect()
    const host = document.createElement('div')
    host.hidden = true
    app.after(host)
    createRoot(host).render(<SourceUpdateAction />)
  }
  const observer = new MutationObserver(start)
  observer.observe(app, { childList: true, subtree: true })
  start()
}
