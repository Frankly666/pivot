import { createContext } from 'react'
import type { WorkItemDto } from '../contracts/api'

/** Both entry points use the current owner's existing board snapshot. */
export const ScheduleTasks = createContext<readonly Pick<WorkItemDto, 'id' | 'goal' | 'repo'>[]>([])
