import { lazy } from 'react'

type OrcaChatViewComponent = typeof import('./OrcaChatTranscript').OrcaChatView
let resolvedOrcaChatView: OrcaChatViewComponent | null = null
let orcaChatPromise: Promise<{ default: OrcaChatViewComponent }> | null = null
export function preloadOrcaChatView() {
  if (!orcaChatPromise) {
    orcaChatPromise = import('./OrcaChatTranscript').then(mod => {
      resolvedOrcaChatView = mod.OrcaChatView
      return { default: mod.OrcaChatView }
    })
  }
  return orcaChatPromise
}
export function getOrcaChatView() { return resolvedOrcaChatView }
export const LazyOrcaChatView = lazy(preloadOrcaChatView)
