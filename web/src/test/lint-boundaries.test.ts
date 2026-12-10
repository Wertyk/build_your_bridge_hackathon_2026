// @vitest-environment node
/// <reference types="node" />
import { spawnSync } from 'node:child_process'
import { copyFileSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it } from 'vitest'

const config = fileURLToPath(new URL('../../.oxlintrc.json', import.meta.url))
const oxlint = fileURLToPath(new URL('../../node_modules/oxlint/bin/oxlint', import.meta.url))

function lint(file: string, contents: string) {
  const project = mkdtempSync(join(tmpdir(), 'countersign-lint-'))
  try {
    copyFileSync(config, join(project, '.oxlintrc.json'))
    mkdirSync(dirname(join(project, file)), { recursive: true })
    writeFileSync(join(project, file), contents)
    const result = spawnSync(process.execPath, [oxlint, '-c', '.oxlintrc.json', file], {
      cwd: project,
      encoding: 'utf8',
    })
    if (result.error) throw result.error
    return result
  } finally {
    rmSync(project, { recursive: true, force: true })
  }
}

describe('UI lint boundaries', () => {
  it.each([
    ['src/features/inbox/components/Invoice.tsx', '@/data/http'],
    ['src/features/inbox/components/Invoice.tsx', '../../../data/http'],
    ['src/components/ui/Card.tsx', '../../../src/data/http'],
    ['src/components/ui/Card.tsx', 'src/data'],
    ['src/App.tsx', './data/useApi'],
  ])('rejects a data import in %s via %s', (file, path) => {
    const result = lint(file, `import '${path}'\n`)
    expect(result.status).toBe(1)
    expect(result.stdout).toContain('no-restricted-imports')
  })

  it.each([
    ['src/components/Invoice.tsx', 'fetch("/api/invoices")'],
    ['src/features/payout/hooks/useTimeline.ts', 'new EventSource("/api/events")'],
    ['src/features/payout/hooks/useTimeline.ts', 'window.fetch("/api/invoices")'],
  ])('rejects direct network access in %s via %s', (file, expression) => {
    const result = lint(file, expression)
    expect(result.status).toBe(1)
    expect(result.stdout).toContain('no-restricted-globals')
  })

  it.each([
    ['src/data/http.ts', 'fetch("/api/invoices"); new EventSource("/api/events")'],
    ['src/features/inbox/hooks/useInbox.ts', 'export { useApi } from "@/data/useApi"'],
  ])('allows %s to use its layer dependencies', (file, contents) => {
    const result = lint(file, contents)
    expect(result.status, result.stdout + result.stderr).toBe(0)
  })
})
