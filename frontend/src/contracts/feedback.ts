export interface FeedbackSubmission {
  command: string
  description: string
  images: string[]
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
}
