import { expect, mock, test } from 'claude-code/testing'
import type { Register } from 'claude-code'

import { actingCheckFailed, shellCheckFailed } from '../hooks/register'

import { engine, OPTIONS, said, tool } from './engine'
import { FAKE, ID, installFake } from './fake'

const ACTING = [
  ['airlock_start', { folder: '/tmp/copy', task: 'x' }],
  ['airlock_tell', { id: ID, message: 'hi' }],
  ['airlock_more', { id: ID, minutes: 60 }],
  ['airlock_stop', { id: ID }],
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
  expect((await $.tool.check({ tool: tool('airlock_start'), input: { folder: '/tmp/copy', task: 'x' }, ...CALL })).decision).toBe('deny')
})

test('where nobody can be asked the hook still asks: the engine itself turns that ask into a deny', OPTIONS, async ($, on) => {
  engine(on)
  mock.clock(on)
  on('tool.check', () => ({ decision: 'allow' as const }))
  // A loop with no approver (a subagent, a teammate, bypass mode): the person's own call must not be refused here.
  for (const [name, input] of ACTING) {
    expect((await $.tool.check({ tool: tool(name), input, tool_use_id: 'toolu_2' })).decision).toBe('ask')
  }
})

test('a call that goes straight out (no tool_use_id: a settings hook, a Monitor watch, a query) is denied', OPTIONS, async ($, on) => {
  engine(on)
  mock.clock(on)
  on('tool.check', () => ({ decision: 'allow' as const }))
  for (const [name, input] of ACTING) {
    const verdict = await $.tool.check({ tool: tool(name), input, approver: 'person' })
    expect(verdict.decision).toBe('deny')
    expect(verdict.reason).toContain('would go straight out')
  }
})

// The kit raises the test's own calls with the engine as `next.origin`, and a plugin whose name starts with `hook:`
// loads no hooks, so the branch for a settings hook's own MCP call (`next.origin.plugin` "hook:<event>") can't be
// raised here. It is the same deny as the one above.

/** A plugin of the test's that asks the engine about a call, as a mod's query does. */
const ASKER: { name: string; register: Register } = {
  name: 'asker',
  register: (on) => {
    on('command.run', { command: 'ask-start' }, async ($) => {
      const verdict = await $.tool.check({ tool: 'mcp__agent-airlock__airlock_start', input: { folder: '/tmp/copy', task: 'x' } })
      return { text: JSON.stringify(verdict) }
    })
  },
}

test('a plugin\u2019s query about start is denied, worded as a question where nothing ran', { ...OPTIONS, plugins: [ASKER] }, async ($, on) => {
  engine(on)
  mock.clock(on)
  on('tool.check', () => ({ decision: 'allow' as const }))
  const r = await $.command.run({ command: 'ask-start', args: '', origin: { kind: 'composer' }, presentation: { isFullscreen: true, columns: 160 } })
  const verdict = JSON.parse(r.text ?? '{}') as { decision?: string; reason?: string }
  expect(verdict.decision).toBe('deny')
  expect(verdict.reason).toContain('Only asked about, nothing ran')
})

test('when the check hook fails, its catch denies start, tell and stop', () => {
  expect(actingCheckFailed().decision).toBe('deny')
})

test('when the shell check hook fails, its catch asks', () => {
  expect(shellCheckFailed().decision).toBe('ask')
})

test('the reading tools are left to the engine', OPTIONS, async ($, on) => {
  engine(on)
  mock.clock(on)
  on('tool.check', () => ({ decision: 'allow' as const }))
  for (const name of ['airlock_guide', 'airlock_status', 'airlock_watch']) {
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
    `${FAKE} run --folder /tmp/copy <<'TASK'\nx\nTASK`,
    `fake-cmd tell ${ID} "go on"`,
    `cd /tmp && ./bin/fake-cmd    stop ${ID}`,
    `echo x | fake-cmd tell ${ID}`,
    `fake-cmd \\\n  stop ${ID}`,
    `fake-cmd more ${ID} 60`,
    `fake-cmd \\\n run --folder /tmp/copy`,
  ]) {
    const verdict = await $.tool.check({ tool: 'Bash', input: { command }, ...CALL })
    expect(verdict.decision, command).toBe('ask')
  }
  for (const command of ['ls -la', `fake-cmd status`, `fake-cmd watch ${ID}`, `fake-cmd guide`, 'my-fake-cmd run --folder x']) {
    expect((await $.tool.check({ tool: 'Bash', input: { command }, ...CALL })).decision, command).toBe('allow')
  }
})

test('a Bash deny stays a deny', OPTIONS, async ($, on) => {
  engine(on)
  mock.clock(on)
  on('tool.check', () => ({ decision: 'deny' as const, reason: 'no' }))
  expect((await $.tool.check({ tool: 'Bash', input: { command: `fake-cmd stop ${ID}` }, ...CALL })).decision).toBe('deny')
})

test('a Monitor command that runs the command\u2019s run, tell or stop is an ask too', OPTIONS, async ($, on) => {
  engine(on)
  mock.clock(on)
  on('tool.check', () => ({ decision: 'allow' as const }))
  const asks = await $.tool.check({ tool: 'Monitor', input: { description: 'x', timeout_ms: 1000, command: `fake-cmd tell ${ID} hi` }, ...CALL })
  expect(asks.decision).toBe('ask')
  const reads = await $.tool.check({ tool: 'Monitor', input: { description: 'x', timeout_ms: 1000, command: `fake-cmd watch ${ID}` }, ...CALL })
  expect(reads.decision).toBe('allow')
})

test('the mod\u2019s own command, by name or path, is asked about like the configured one', { options: {} }, async ($, on) => {
  engine(on)
  mock.clock(on)
  on('tool.check', () => ({ decision: 'allow' as const }))
  const check = async (command: string) => (await $.tool.check({ tool: 'Bash', input: { command }, ...CALL })).decision
  for (const command of [
    `agent-airlock run --folder /tmp/copy x`,
    `/home/me/mods/agent-airlock/bin/agent-airlock stop ${ID}`,
    `"/home/me/my mods/bin/agent-airlock" tell ${ID} hi`,
    `python3 ./bin/agent-airlock run --folder /tmp/copy x`,
    'agent-airlock setup',
    'agent-airlock setup --update',
    'agent-airlock limit unlimited',
    'agent-airlock limit 10',
    'agent-airlock sites add evil.example',
    '/x/agent-airlock sites remove github',
    'agent-airlock preset save review --minutes 240',
    'agent-airlock preset remove review',
    'agent-airlock packages fill /tmp/x',
    'agent-airlock packages empty',
  ]) {
    expect(await check(command), command).toBe('ask')
  }
  for (const command of ['agent-airlock status', 'agent-airlock limit', 'agent-airlock sites', 'agent-airlock sites show', 'agent-airlock preset', 'agent-airlock packages', 'agent-airlock preset show review', `agent-airlock watch ${ID}`, 'ls bin/agent-airlock']) {
    expect(await check(command), command).toBe('allow')
  }
})

test('with another command configured, the mod\u2019s own is still asked about', OPTIONS, async ($, on) => {
  engine(on)
  mock.clock(on)
  on('tool.check', () => ({ decision: 'allow' as const }))
  const verdict = await $.tool.check({ tool: 'Bash', input: { command: 'agent-airlock run --folder /tmp/x y' }, ...CALL })
  expect(verdict.decision).toBe('ask')
})
