export type NativeChatMcpIdentity = { server: string; tool: string }

export type NativeChatToolCallBlock = {
  type: 'tool-call'
  name: string
  input: unknown
  mcpIdentity?: NativeChatMcpIdentity
}

type NativeChatTextBlock = { type: 'text'; text: string }
type NativeChatToolResultBlock = { type: 'tool-result'; output: string }
type NativeChatImageRefBlock = { type: 'image-ref'; path?: string; url?: string; alt?: string }

export type NativeChatBlock =
  | NativeChatTextBlock
  | NativeChatToolCallBlock
  | NativeChatToolResultBlock
  | NativeChatImageRefBlock

export function isToolCallBlock(block: NativeChatBlock): block is NativeChatToolCallBlock {
  return block.type === 'tool-call'
}
