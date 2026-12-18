import { expect, mock, test } from 'claude-code/testing'

import { engine, OPTIONS, said, tool } from './engine'
import { ID, installFake } from './fake'

const ACTING = [
  ['isolated_start', { folder: '/tmp/copy', task: 'x' }],
  ['isolated_tell', { id: ID, message: 'hi' }],
  ['isolated_stop', { id: ID }],
] as const

test('start, tell and stop are an ask even where a rule would allow them', OPTIONS, async ($, on) => {
  engine(on)
  mock.clock(on)
  // Beneath the plugin: the engine's verdict, an allow (say the person added an allow rule).
  on('tool.check', () => ({ decision: 'allow' as const }))
  for (const [name, input] of ACTING) {
    const verdict = await $.tool.check({ tool: tool(name), input })
    expect(verdict.decision).toBe('ask')
  }
})

test('a deny beneath stands', OPTIONS, async ($, on) => {
  engine(on)
  mock.clock(on)
  on('tool.check', () => ({ decision: 'deny' as const, reason: 'blocked by policy' }))
  const verdict = await $.tool.check({ tool: tool('isolated_start'), input: { folder: '/tmp/copy', task: 'x' } })
  expect(verdict.decision).toBe('deny')
})

test('the reading tools are left to the engine', OPTIONS, async ($, on) => {
  engine(on)
  mock.clock(on)
  on('tool.check', () => ({ decision: 'allow' as const }))
  for (const name of ['isolated_guide', 'isolated_status', 'isolated_watch']) {
    const verdict = await $.tool.check({ tool: tool(name), input: { id: ID } })
    expect(verdict.decision).toBe('allow')
  }
})

test('with nobody to say yes, start, tell and stop do not run', OPTIONS, async ($, on) => {
  engine(on)
  const calls = installFake(on)
  mock.clock(on)
  on('tool.check', () => ({ decision: 'allow' as const }))
  for (const [name, input] of ACTING) {
    const r = await $.tool.call({ tool: tool(name), ...input })
    expect(r.deny !== undefined || r.isError === true).toBe(true)
    expect(said(r)).not.toContain('Sent.')
  }
  expect(calls).toHaveLength(0)
})
