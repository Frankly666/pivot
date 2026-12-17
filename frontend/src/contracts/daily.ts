export interface Thread { id: string; title: string; updated_at: string }
export interface Question {
  client_message_id: string
  text: string
  attachments: { handle: string }[]
}
export interface AgentProbe {
  installed: boolean | null
  adapter: boolean
  managed_setup?: boolean
}
