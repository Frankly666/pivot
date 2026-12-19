type Choice = { outcome: 'accepted' | 'dismissed' }
interface InstallPrompt extends Event {
  prompt(): Promise<Choice | void>
  userChoice?: Promise<Choice>
}

type State = 'manual' | 'insecure' | 'ready' | 'prompting' | 'accepted' | 'dismissed' | 'failed' | 'installed' | 'standalone'

// Start listening at boot. The settings pane may load long after the browser offers installation.
export function createInstallWindow(browser?: Window) {
  const listeners = new Set<() => void>()
  const display = browser?.matchMedia?.('(display-mode: standalone), (display-mode: window-controls-overlay)')
  const navigator = browser?.navigator as (Navigator & { standalone?: boolean }) | undefined
  let state: State = browser && !browser.isSecureContext ? 'insecure' : 'manual'
  let pending: InstallPrompt | undefined

  function notify() {
    listeners.forEach(listener => listener())
  }

  function snapshot(): State {
    return display?.matches || navigator?.standalone ? 'standalone' : state
  }

  if (browser && state !== 'insecure') {
    display?.addEventListener?.('change', notify)
    browser.addEventListener('beforeinstallprompt', event => {
      const prompt = event as InstallPrompt
      if (typeof prompt.prompt !== 'function' || snapshot() === 'standalone') return
      event.preventDefault()
      pending = prompt
      state = 'ready'
      notify()
    })
    browser.addEventListener('appinstalled', () => {
      pending = undefined
      state = 'installed'
      notify()
    })
  }

  async function install() {
    if (!pending || snapshot() !== 'ready') return
    const prompt = pending
    pending = undefined
    state = 'prompting'
    notify()
    let result: State
    try {
      const choice = await prompt.prompt() ?? await prompt.userChoice
      result = choice?.outcome ?? 'failed'
    } catch {
      result = 'failed'
    }
    // appinstalled or a fresh offer may already have arrived while the prompt was open.
    if (state === 'prompting') {
      state = result
      notify()
    }
  }

  return {
    snapshot,
    install,
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => listeners.delete(listener)
    },
  }
}

export const installWindow = createInstallWindow(typeof window === 'undefined' ? undefined : window)

// A temporary window uses the normal entry and session, never the current URL's query or fragment.
export function openPivotWindow(browser: Window) {
  browser.open(new URL('/pivot2/', browser.location.origin).href, '_blank',
    'popup,noopener,noreferrer,width=1280,height=840')
}
