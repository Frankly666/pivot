import Blocks from 'kubai-icons-react/line/icons/blocks'
import Clock from 'kubai-icons-react/line/icons/clock'
import Kanban from 'kubai-icons-react/line/icons/kanban'
import MessageCircle from 'kubai-icons-react/line/icons/message-circle'
import NotebookPen from 'kubai-icons-react/line/icons/notebook-pen'
import Settings from 'kubai-icons-react/line/icons/settings'
import { createLucideIcon } from 'lucide-react'
import { lineIcon } from './KubaiIcon'

// Keep the destination classes shared by the rail and the order editor.
export const WorkBoard = lineIcon(Kanban, 'lucide lucide-pivot-board')
export const Conversation = lineIcon(MessageCircle, 'lucide lucide-pivot-conversation')
export const Extensions = lineIcon(Blocks, 'lucide lucide-pivot-extensions')
export const Schedule = lineIcon(Clock, 'lucide lucide-pivot-schedule')
export const Feedback = lineIcon(NotebookPen, 'lucide lucide-pivot-feedback')
export const Preferences = lineIcon(Settings, 'lucide lucide-pivot-preferences')

// The open ring distinguishes the release action from a generic up arrow.
export const Upgrade = createLucideIcon('PivotUpgrade', [
  ['path', { d: 'M21.4 9a9.85 9.85 0 1 1-4.2-5.4', key: 'orbit' }],
  ['path', { d: 'M12 16.8V7.4m-4 4 4-4 4 4', key: 'upgrade' }],
])
