import { expect, mock, test } from 'claude-code/testing'

import { engine, OPTIONS, said, tool } from './engine'
import { FAKE, ID, installFake } from './fake'

const ACTING = [
  ['isolated_start', { folder: '/tmp/copy', task: 'x' }],
  ['isolated_tell', { id: ID, message: 'hi' }],
  ['isolated_stop', { id: ID }],
] as const
/** The question about a real call, from a loop a person answers. */
const CALL = { tool_use_id: 'toolu_1', approver: 'person' as const }

test('start, tell and stop are an ask even where a rule would allow them', OPTIONS, async ($, on) => {
  engine(on)
  mock.clock(on)
  // Beneath the plugin: the engine's verdict, an allow (say the person added an allow rule).
  on('tool.check', () => ({ decision: 'allow' as const }))
  for (const [name, input] of ACTING) {
    expect((await $.tool.check({ tool: tool(name), input, ...CALL })).decision).toBe('ask')
  }
})

test('a deny beneath stands', OPTIONS, async ($, on) => {
  engine(on)
  mock.clock(on)
  on('tool.check', () => ({ decision: 'deny' as const, reason: 'blocked by policy' }))
  expect((await $.tool.check({ tool: tool('isolated_start'), input: { folder: '/tmp/copy', task: 'x' }, ...CALL })).decision).toBe('deny')
})

test('where nobody can be asked, start, tell and stop are denied, not asked', OPTIONS, async ($, on) => {
  engine(on)
  mock.clock(on)
  on('tool.check', () => ({ decision: 'allow' as const }))
  for (const [name, input] of ACTING) {
    expect((await $.tool.check({ tool: tool(name), input, tool_use_id: 'toolu_2' })).decision).toBe('deny')
  }
})

test('a call that goes straight out (no tool_use_id: a settings hook, a Monitor watch, a query) is denied', OPTIONS, async ($, on) => {
  engine(on)
  mock.clock(on)
  on('tool.check', () => ({ decision: 'allow' as const }))
  for (const [name, input] of ACTING) {
    const verdict = await $.tool.check({ tool: tool(name), input, approver: 'person' })
    expect(verdict.decision).toBe('deny')
  }
})

test('the reading tools are left to the engine', OPTIONS, async ($, on) => {
  engine(on)
  mock.clock(on)
  on('tool.check', () => ({ decision: 'allow' as const }))
  for (const name of ['isolated_guide', 'isolated_status', 'isolated_watch']) {
    expect((await $.tool.check({ tool: tool(name), input: { id: ID }, ...CALL })).decision).toBe('allow')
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

test('Bash running the command’s run, tell or stop (any path to it) is an ask', OPTIONS, async ($, on) => {
  engine(on)
  mock.clock(on)
  on('tool.check', () => ({ decision: 'allow' as const }))
  for (const command of [
    `${FAKE} isolated run --folder /tmp/copy <<'TASK'\nx\nTASK`,
    `fake-cmd isolated tell ${ID} "go on"`,
    `cd /tmp && ./bin/fake-cmd  isolated   stop ${ID}`,
    `echo x | fake-cmd isolated tell ${ID}`,
  ]) {
    const verdict = await $.tool.check({ tool: 'Bash', input: { command }, ...CALL })
    expect(verdict.decision, command).toBe('ask')
  }
  for (const command of ['ls -la', `fake-cmd isolated status`, `fake-cmd isolated watch ${ID}`, `fake-cmd isolated guide`, 'my-fake-cmd isolated run --folder x']) {
    expect((await $.tool.check({ tool: 'Bash', input: { command }, ...CALL })).decision, command).toBe('allow')
  }
})

test('a Bash deny stays a deny', OPTIONS, async ($, on) => {
  engine(on)
  mock.clock(on)
  on('tool.check', () => ({ decision: 'deny' as const, reason: 'no' }))
  expect((await $.tool.check({ tool: 'Bash', input: { command: `fake-cmd isolated stop ${ID}` }, ...CALL })).decision).toBe('deny')
})
