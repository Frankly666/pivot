import { Component, type ErrorInfo, type ReactNode } from 'react'

interface Props {
  readonly children: ReactNode
  readonly label: string
}

interface State {
  readonly error: Error | null
}

/**
 * A failed dynamic import otherwise leaves a Suspense fallback on screen
 * forever. Keep the failure local to the selected surface and give the user a
 * deterministic recovery action. The application shell and the last good page
 * remain mounted around this boundary.
 */
export class LazySurface extends Component<Props, State> {
  state: State = { error: null }

  static getDerivedStateFromError(error: unknown): State {
    return { error: error instanceof Error ? error : new Error('页面加载失败') }
  }

  componentDidCatch(_error: Error, _info: ErrorInfo) {
    // Deliberately keep this boundary side-effect free. The host may be offline
    // and a console report must never become another failed network request.
  }

  render() {
    if (this.state.error) {
      return (
        <div className="mission-empty surface-load-error" role="alert" data-surface-load-error>
          <div className="surface-load-error__card">
            <strong className="surface-load-error__title">{this.props.label}暂时无法打开</strong>
            <p className="surface-load-error__desc">页面资源没有完整加载。请重试，仍失败时检查控制面连接。</p>
            <button type="button" className="pivot-btn surface-load-error__btn" onClick={() => window.location.reload()}>
              重新加载
            </button>
          </div>
        </div>
      )
    }
    return this.props.children
  }
}
