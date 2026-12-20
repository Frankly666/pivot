import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import postcss from 'postcss'
import { PRECOMPILED_CSS_DIRECTIVES, stripPrecompiledCssDirectives } from '../vite.config'

const root = resolve(import.meta.dirname, '..')
const read = (name: string) => readFileSync(resolve(root, name), 'utf8')

describe('Orca chat style loading', () => {
  it('keeps only critical Orca layers in the board entry', () => {
    const main = read('src/main.tsx')
    const composer = read('src/features/mission/OrcaComposer.tsx')
    const critical = read('src/styles/orca-native-chat.critical.css')
    const chat = read('src/styles/orca-native-chat.chat.css')
    expect(main).toContain("./styles/orca-native-chat.critical.css")
    expect(main).not.toContain("./styles/orca-native-chat.generated.css")
    expect(main).not.toContain("./styles/orca-native-chat.css")
    expect(composer).toContain("../../styles/orca-native-chat.chat.css")
    expect(composer).toContain("../../styles/orca-native-chat.css")
    expect(critical).not.toContain('@layer utilities {')
    expect(critical).toContain('@layer theme')
    expect(chat).toContain('@layer utilities {')
    expect(chat).not.toContain('.editor-header-copy-toast')
    expect(chat.length).toBeLessThan(150_000)
  })

  it('strips only precompiled directives while preserving runtime rules', async () => {
    const source = `@source "x"; @theme { --x: 1 } @custom-variant foo (&:hover); @utility custom { color: red } .chat { @apply shadow-xs; animation: spin 1s linear; } @keyframes spin { to { opacity: 0 } } @media (hover: hover) { .chat:hover { color: blue } }`
    const result = await postcss([{ postcssPlugin: 'test-strip', Once: stripPrecompiledCssDirectives }]).process(source, { from: undefined })
    expect(result.css).not.toMatch(/@(source|theme|custom-variant|utility|apply|config)/)
    expect(result.css).toContain('.chat')
    expect(result.css).toContain('@keyframes spin')
    expect(result.css).toContain('@media (hover: hover)')
    expect(PRECOMPILED_CSS_DIRECTIVES).toEqual(['source', 'config', 'theme', 'custom-variant', 'utility', 'apply'])
  })
})
