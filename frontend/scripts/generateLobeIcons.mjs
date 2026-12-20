// Refresh only the audited modules, without installing the package's UI peers.
import { execFileSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'

const version = '6.21.0'
const sha512 = 'ANEV7R18wYm9rdgFsBItzF/hJeUVbNhjTeZ+xRTqkNTVm8utkSDU77YtByi/TeGmeDo3zi4VUHCtQsBJ7WfbJw=='
const marks = {
  ClaudeCode: 'Color', Codex: 'Color', Pi: 'Mono', Cursor: 'Mono',
  GeminiCLI: 'Color', OpenCode: 'Mono', Goose: 'Mono', Magpie: 'Mono',
}
const temp = mkdtempSync(join(tmpdir(), 'pivot-icons-'))
const dest = join(import.meta.dirname, '../src/vendor/lobe-icons')
try {
  execFileSync('npm', ['pack', '--ignore-scripts', '--silent', '@lobehub/icons@' + version], { cwd: temp })
  const archive = join(temp, 'lobehub-icons-' + version + '.tgz')
  if (createHash('sha512').update(readFileSync(archive)).digest('base64') !== sha512) {
    throw new Error('LobeHub icons tarball integrity mismatch')
  }
  function copy(source, target, name) {
    const body = execFileSync('tar', ['-xOf', archive, 'package/' + source], { encoding: 'utf8' })
      .replaceAll('../style.mjs', './' + name + '-style.mjs')
      .replaceAll('../../hooks/useFillId.mjs', './useFillId.mjs')
      .replace(/\s*\/\/# sourceMappingURL=.*\s*$/, '\n')
    writeFileSync(join(dest, target), body)
  }
  copy('LICENSE', 'LICENSE')
  copy('es/hooks/useFillId.mjs', 'useFillId.mjs')
  for (const [name, variant] of Object.entries(marks)) {
    copy('es/' + name + '/style.mjs', name + '-style.mjs')
    copy('es/' + name + '/components/' + variant + '.mjs', name + '-' + variant + '.mjs', name)
  }
} finally {
  rmSync(temp, { recursive: true, force: true })
}
