import { useViews, views } from './plugins'
export type { ScreenEntry } from './plugins'
export const SCREENS = views.screens
export function useScreens() {
  return useViews().screens
}
