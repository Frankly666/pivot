/** Per-task quick-input state: draft, pending, failed submission identity and error. Lives at the wall so a card can change column without losing its draft. */

import { useCallback, useState } from 'react'
import type { MessageSubmissionDto } from '../../contracts/api'
import { createClientMessageId, sameSubmission } from '../../lib/submissions'

export interface CardDraftState {
  readonly draft: string
  readonly pending: boolean
  readonly failed: MessageSubmissionDto | null
  readonly error: string | null
}

const EMPTY: CardDraftState = { draft: '', pending: false, failed: null, error: null }

export interface CardDrafts {
  readonly states: Readonly<Record<string, CardDraftState>>
  readonly get: (taskId: string) => CardDraftState
  readonly setDraft: (taskId: string, text: string) => void
  /** Reuses the failed submission (same client_message_id) when text and task match, so a retry is idempotent. */
  readonly begin: (taskId: string, text: string) => MessageSubmissionDto
  readonly succeed: (taskId: string) => void
  readonly fail: (taskId: string, submission: MessageSubmissionDto, message: string) => void
}

export function useCardDrafts(): CardDrafts {
  const [states, setStates] = useState<Readonly<Record<string, CardDraftState>>>({})
  const get = useCallback((taskId: string): CardDraftState => states[taskId] ?? EMPTY, [states])
  const patch = useCallback((taskId: string, next: Partial<CardDraftState>) => {
    setStates((current) => ({ ...current, [taskId]: { ...(current[taskId] ?? EMPTY), ...next } }))
  }, [])
  const setDraft = useCallback((taskId: string, text: string) => {
    setStates((current) => {
      const prev = current[taskId] ?? EMPTY
      if (prev.draft === text) return current
      return { ...current, [taskId]: { ...prev, draft: text } }
    })
  }, [])
  const begin = useCallback((taskId: string, text: string): MessageSubmissionDto => {
    const candidate: MessageSubmissionDto = { client_message_id: createClientMessageId(), text, task_ref: taskId, attachments: [] }
    const previous = states[taskId]?.failed
    const submission = previous && sameSubmission(previous, candidate) ? previous : candidate
    patch(taskId, { pending: true, error: null })
    return submission
  }, [states, patch])
  const succeed = useCallback((taskId: string) => {
    setStates((current) => ({ ...current, [taskId]: EMPTY }))
  }, [])
  const fail = useCallback((taskId: string, submission: MessageSubmissionDto, message: string) => {
    patch(taskId, { pending: false, failed: submission, error: message })
  }, [patch])
  return { states, get, setDraft, begin, succeed, fail }
}
