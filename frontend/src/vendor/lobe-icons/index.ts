// See scripts/generateLobeIcons.mjs for the pinned release and extraction.
import type { ComponentType, SVGProps } from 'react'
import ClaudeCodeColor from './ClaudeCode-Color.mjs'
import CodexColor from './Codex-Color.mjs'
import PiMono from './Pi-Mono.mjs'
import CursorMono from './Cursor-Mono.mjs'
import GeminiCLIColor from './GeminiCLI-Color.mjs'
import OpenCodeMono from './OpenCode-Mono.mjs'
import GooseMono from './Goose-Mono.mjs'

export type LobeMark = ComponentType<SVGProps<SVGSVGElement> & { readonly size?: string | number }>

export const LOBE_MARKS: Readonly<Record<string, LobeMark>> = {
  'claude-code': ClaudeCodeColor as LobeMark,
  codex: CodexColor as LobeMark,
  pi: PiMono as LobeMark,
  cursor: CursorMono as LobeMark,
  gemini: GeminiCLIColor as LobeMark,
  opencode: OpenCodeMono as LobeMark,
  goose: GooseMono as LobeMark,
}
