import { createContext, useContext } from 'react'

export const PortalContainerContext = createContext<HTMLElement | null | undefined>(undefined)

/** Orca's Radix portals render into document.body, outside `[data-orca-agents]`. The vendored
 * settings stylesheet scopes its Tailwind utilities and every light/dark token block to
 * `[data-orca-agents]` (the pane) and `[data-orca-portal]` (this marker), so portaled menus,
 * tooltips, popovers and dialogs keep their donor styles without leaking any of them to the
 * HUD. Only Orca's own portals go through `usePortalContainer`; Pivot2/Multica overlays never
 * receive this attribute. */
export const ORCA_PORTAL_ATTR = 'data-orca-portal'

/** `container` prop shared by every Orca ui/* portal component. Radix appends its portal
 * wrapper to the resolved container (document.body by default). Because every Orca ui/*
 * portal component calls this hook (and only those do), the observer is started on the first
 * Orca portal and tags ONLY body-level wrappers added from then on. HUD / Multica overlays
 * mounted before or outside that window never carry Orca slots; explicit host-owned containers
 * keep their own styling. */
let tagger: MutationObserver | null = null

function tagOrcaPortal(node: Node): void {
  if (!(node instanceof HTMLElement) || node.parentElement !== document.body) return
  if (node.hasAttribute(ORCA_PORTAL_ATTR)) return
  if (!node.querySelector('[data-slot]')) return
  node.setAttribute(ORCA_PORTAL_ATTR, '')
}

export function usePortalContainer(portalContainer?: HTMLElement | null) {
  const inheritedContainer = useContext(PortalContainerContext)
  const container = portalContainer === undefined ? inheritedContainer : portalContainer
  if ((container === undefined || container === null) && typeof document !== 'undefined' && !tagger) {
    tagger = new MutationObserver((records) => {
      for (const record of records) {
        for (const node of record.addedNodes) {
          // Radix inserts the portal wrapper first, then its content during React's commit.
          tagOrcaPortal(node)
          queueMicrotask(() => tagOrcaPortal(node))
        }
      }
    })
    tagger.observe(document.body, { childList: true, subtree: true })
  }
  return container
}
