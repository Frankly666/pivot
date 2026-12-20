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
        <div className="mission-empty" role="alert" data-surface-load-error>
          <strong>{this.props.label}暂时无法打开</strong>
          <p>页面资源没有完整加载。请重试，仍失败时检查控制面连接。</p>
          <button type="button" className="pivot-btn" onClick={() => window.location.reload()}>
            重新加载
          </button>
        </div>
      )
    }
    return this.props.children
  }
}
