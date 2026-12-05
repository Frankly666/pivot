/* UX-TWO · 逐文件照抄出处（A 阶段 FILE-features__mission__GenericArtifactCard.md）
 * 权威成品：.artifacts/ui-explore/js/app.js:391 (data-act="quick-send")；
 * 内核契约：.artifacts/ui-explore/js/kernel.js:178,205,345（6 态 / 3 门禁 / 5 回合态）；
 * 词表与动效：.artifacts/ui-explore/styles/app.css、styles/tokens.css；
 * U1 官方几何：docs/u1-verification.md（card 320 / dock 820 / host 320×240 / sheet 298×156）；
 * 本清单只记录出处与逐字口径，不新增状态、文案、动效或审美。
 */
import type { RendererProps } from '../../registry/renderers'

export default function GenericArtifactCard({ artifact, href }: RendererProps) {
  return (
    <a className="chip" href={href ?? artifact.uri} target="_blank" rel="noreferrer">
      <span>{artifact.title || artifact.kind}</span>
      {artifact.size ? <span>({artifact.size} B)</span> : null}
    </a>
  )
}
