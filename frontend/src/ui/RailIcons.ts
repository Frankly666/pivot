import { createLucideIcon } from 'lucide-react'

// 24-unit master. Round forms overshoot the tiles, and the open contours
// carry slightly more ink. The same paths appear in the order editor.
export const WorkBoard = createLucideIcon('PivotBoard', [
  ['rect', { x: 2.5, y: 3, width: 19, height: 18, rx: 4, key: 'frame' }],
  ['path', { d: 'M9.5 3.5v17M13.5 8h4M13.5 12h2.75', key: 'lanes' }],
])

export const Conversation = createLucideIcon('PivotConversation', [
  ['path', { d: 'M12 2.75c5.6 0 10 3.76 10 8.7s-4.4 8.8-10 8.8c-1.24 0-2.52-.2-3.68-.57l-4.1 1.52a.8.8 0 0 1-1.06-.91l.85-3.87A8.1 8.1 0 0 1 2 11.45c0-4.94 4.4-8.7 10-8.7Z', key: 'bubble' }],
  ['path', { d: 'M8.5 11.6h7', key: 'line' }],
])

export const Extensions = createLucideIcon('PivotExtensions', [
  ['rect', { x: 2.75, y: 3, width: 7, height: 7, rx: 2, key: 'a' }],
  ['rect', { x: 2.75, y: 14, width: 7, height: 7, rx: 2, key: 'b' }],
  ['rect', { x: 13.75, y: 14, width: 7, height: 7, rx: 2, key: 'c' }],
  ['path', { d: 'M17.25 2.75v7.5M13.5 6.5H21', key: 'add' }],
])

export const Schedule = createLucideIcon('PivotSchedule', [
  ['circle', { cx: 12, cy: 12, r: 9.75, key: 'dial' }],
  ['path', { d: 'M12 6.4v5.8l3.85 2.3', key: 'hands' }],
])

export const Feedback = createLucideIcon('PivotFeedback', [
  ['path', { d: 'M11 3.5H6.5a4 4 0 0 0-4 4v10a4 4 0 0 0 4 4h10a4 4 0 0 0 4-4V13', key: 'note' }],
  ['path', { d: 'm9 11.5 8.6-8.6a2.45 2.45 0 0 1 3.5 3.45l-8.6 8.6L8 16Z', key: 'pen' }],
])

export const Upgrade = createLucideIcon('PivotUpgrade', [
  ['path', { d: 'M21.4 9a9.85 9.85 0 1 1-4.2-5.4', key: 'orbit' }],
  ['path', { d: 'M12 16.8V7.4m-4 4 4-4 4 4', key: 'upgrade' }],
])

export const Preferences = createLucideIcon('PivotPreferences', [
  ['path', { d: 'M9 4.5 10 2h4l1 2.5 2 .99 2.6-.35 2 3.57-1.62 2.12v2.34l1.62 2.12-2 3.57-2.6-.35-2 .99L14 22h-4l-1-2.5-2-.99-2.6.35-2-3.57 1.62-2.12v-2.34L2.4 8.71l2-3.57 2.6.35Z', key: 'body' }],
  ['circle', { cx: 12, cy: 12, r: 3.5, key: 'hub' }],
])
