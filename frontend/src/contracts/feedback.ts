export interface FeedbackSubmission {
  command: string
  description: string
  images: string[]
}

export type FeedbackReasonCode =
  | 'analysis_fallback'
  | 'github_auth'
  | 'github_repo'
  | 'github_rate_limit'
  | 'github_timeout'
  | 'github_unknown'
  | 'reconcile_pending'

export type FeedbackPublishStage = 'analysis' | 'local' | 'reconcile' | 'published'

export const feedbackReasonLabels: Record<FeedbackReasonCode, string> = {
  analysis_fallback: '模型整理未完成，仅据原文与图数待核实',
  github_auth: 'GitHub 未登录或授权失效，发布已暂停',
  github_repo: 'GitHub 仓库不可用，发布已暂停',
  github_rate_limit: 'GitHub 接口限流，稍后自动重试',
  github_timeout: 'GitHub 请求超时，稍后自动重试',
  github_unknown: 'GitHub 发布暂时失败，稍后自动重试',
  reconcile_pending: '发布结果待核对，不会重复发布',
}

export function feedbackReasonLabel(code: string | null | undefined) {
  if (!code || !Object.prototype.hasOwnProperty.call(feedbackReasonLabels, code)) return ''
  return feedbackReasonLabels[code as FeedbackReasonCode]
}

export interface FeedbackItem {
  id: string
  created_at: string
  description: string
  count: number
  title: string | null
  status: 'pending' | 'processing' | 'verifying' | 'resolved'
  retrying: boolean
  issue: number | null
  reason_code: FeedbackReasonCode | null
  publish_stage: FeedbackPublishStage
  post_uncertain: boolean
}
