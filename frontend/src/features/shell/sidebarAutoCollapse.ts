export function shouldAutoCollapseWorkPanel(
  viewportWidth: number,
  taskDrawerOpen: boolean,
  secondPaneOpen = false,
): boolean {
  if (!Number.isFinite(viewportWidth)) return false
  if (secondPaneOpen) return viewportWidth < 1480
  return taskDrawerOpen && viewportWidth < 1280
}

export function shouldAutoCollapseDailySidebar(viewportWidth: number, sidebarOpen: boolean): boolean {
  return Number.isFinite(viewportWidth) && sidebarOpen && viewportWidth < 1100
}
