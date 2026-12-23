// The "always" mode: who turns it on, what stops asking, what is told, and the hook on the Agent tool.
import { expect, mock, test } from 'claude-code/testing'
import type { Engine } from 'claude-code/testing'
import type { On, ToolCheckResult } from 'claude-code'

import { engine, run, said, tool, typed, yes } from './engine'
import { FAKE, ID, OTHER, installFake, type FakeOptions } from './fake'

const PROJECT = '/tmp/project'
const mode = (tellSessions: string, more: Record<string, string> = {}) => ({ options: { command: FAKE, tellSessions, ...more } })
const OFF = mode('off')
const CAN = mode('can')
const ALWAYS = mode('always', { maxSessions: '3' })

async function session($: Engine, on: On, o: FakeOptions & { verdict?: Partial<ToolCheckResult> } = {}) {
  let id = 'session-1'
  engine(on, { sessionId: () => id })
  const calls = installFake(on, o)
  const clock = mock.clock(on)
  yes(on)
  on('tool.check', () => ({ decision: 'ask' as const, ...o.verdict }))
  on('prompt.compose', () => ({ sections: [] }))
  const spawned: string[] = []
  on('tool.call', { tool: 'Agent' }, (_$, e) => {
    spawned.push(e.prompt)
    return { result: 'the sub-agent ran' as never }
  })
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  return { calls, clock, spawned, cleared: () => void (id = 'session-2') }
}
const slash = async ($: Engine, args: string, kind?: 'composer' | 'sdk' | 'bridge') => (await $.command.run(typed(args, kind))).text ?? ''
const check = async ($: Engine, name: string, input: Record<string, unknown> = {}) =>
  (await $.tool.check({ tool: tool(name), input, tool_use_id: 'toolu_check' })).decision
/** What start, then tell, more and stop of [id], come to. */
const acting = async ($: Engine, id = ID) => [
  await check($, 'airlock_start', { folder: PROJECT, task: 'x' }),
  await check($, 'airlock_tell', { id, message: 'go on' }),
  await check($, 'airlock_more', { id }),
  await check($, 'airlock_stop', { id }),
]
const begin = ($: Engine) => run($, 'airlock_start', { folder: '/tmp/copy', task: 'x' })
const prompt = async ($: Engine) =>
  (await $.prompt.compose({ model: 'm', promptModel: 'm', surfaces: ['terminal'], tools: [], outputStyle: null, traits: [] })).sections
    .map((s) => s.text)
    .join('\n')
const agent = async ($: Engine, text: string, type?: string) =>
  said(await $.tool.call({ tool: 'Agent', description: 'work', prompt: text, ...(type ? { subagent_type: type } : {}) }))
const SENT_BACK = 'give this work to an isolated session instead'

for (const [name, options] of [['off', OFF], ['can', CAN]] as const) {
  test(`${name}: start, tell and stop all ask, this session’s own too`, options, async ($, on) => {
    await session($, on)
    await begin($)
    expect(await acting($)).toEqual(['ask', 'ask', 'ask', 'ask'])
  })

  test(`${name}: a call to the Agent tool goes through`, options, async ($, on) => {
    const { spawned } = await session($, on)
    expect(await agent($, 'refactor it')).toContain('the sub-agent ran')
    expect(spawned).toEqual(['refactor it'])
  })
}

test('always: start doesn’t ask; tell and stop don’t for what this session started', ALWAYS, async ($, on) => {
  await session($, on)
  expect(await check($, 'airlock_start', { folder: PROJECT })).toBe('allow')
  expect(await check($, 'airlock_tell', { id: ID, message: 'x' })).toBe('ask')
  await begin($)
  expect(await acting($)).toEqual(['allow', 'allow', 'allow', 'allow'])
})

test('always: tell and stop for any other session still ask, one it only watched too', ALWAYS, async ($, on) => {
  const { clock } = await session($, on)
  await begin($)
  await $.command.run(typed(`watch ${OTHER}`))
  await clock.settle()
  expect(await acting($, OTHER)).toEqual(['allow', 'ask', 'ask', 'ask'])
  expect(await check($, 'airlock_stop')).toBe('ask')
})

test('always: under another session id (after /clear) what was started before asks again', ALWAYS, async ($, on) => {
  const { cleared } = await session($, on)
  await begin($)
  cleared()
  expect(await acting($)).toEqual(['allow', 'ask', 'ask', 'ask'])
})

test('always: Bash running the command still asks', ALWAYS, async ($, on) => {
  await session($, on, { verdict: { decision: 'allow' } })
  for (const command of ['fake-cmd run --folder /tmp/copy x', `fake-cmd stop ${ID}`, 'agent-airlock limit 10']) {
    expect((await $.tool.check({ tool: 'Bash', input: { command }, tool_use_id: 't' })).decision, command).toBe('ask')
  }
})

for (const [name, options] of [['off', OFF], ['can', CAN], ['always', ALWAYS]] as const) {
  test(`${name}: a deny rule wins`, options, async ($, on) => {
    await session($, on, { verdict: { decision: 'deny', reason: 'no', rule: 'mcp__agent-airlock__airlock_start' } })
    await begin($)
    expect(await acting($)).toEqual(['deny', 'deny', 'deny', 'deny'])
  })
}

for (const [what, verdict] of [
  ['an ask rule', { rule: 'mcp__agent-airlock__airlock_start' }],
  ['a settings hook’s ask', { hook: 'PreToolUse' }],
  ['another mod’s ask', { plugin: 'careful' }],
] as const) {
  test(`always: ${what} still asks`, ALWAYS, async ($, on) => {
    await session($, on, { verdict })
    await begin($)
    expect(await acting($)).toEqual(['ask', 'ask', 'ask', 'ask'])
  })
}

test('always: a call nobody is asked about is still denied', ALWAYS, async ($, on) => {
  await session($, on)
  expect((await $.tool.check({ tool: tool('airlock_start'), input: {} })).decision).toBe('deny')
})

test('/airlock context always typed by the person says first what it means, then holds', CAN, async ($, on) => {
  await session($, on)
  const text = await slash($, 'context always')
  expect(text.split('\n')[0]).toBe('Always: Claude starts isolated sessions by itself, without asking you, up to 1 at once, and each one uses your plan.')
  expect(await check($, 'airlock_start', { folder: PROJECT })).toBe('allow')
  expect(await prompt($)).toContain('without asking each time')
  expect(await agent($, 'refactor it')).toContain(SENT_BACK)
})

test('/airlock context always says what it means even while not ready', CAN, async ($, on) => {
  await session($, on, { state: 'off' })
  expect(await slash($, 'context always')).toMatch(/^Always: Claude starts isolated sessions by itself/)
})

test('/airlock context always not typed by the person turns nothing on', CAN, async ($, on) => {
  await session($, on)
  expect(await slash($, 'context always', 'sdk')).toContain('only when you type it')
  expect(await check($, 'airlock_start')).toBe('ask')
})

test('a typed always doesn’t outlast its session id', CAN, async ($, on) => {
  const { cleared } = await session($, on)
  await slash($, 'context always')
  cleared()
  expect(await check($, 'airlock_start')).toBe('ask')
})

for (const word of ['off', 'can']) {
  test(`/airlock context ${word} takes always back for the session`, ALWAYS, async ($, on) => {
    await session($, on)
    await begin($)
    await slash($, `context ${word}`)
    expect(await acting($)).toEqual(['ask', 'ask', 'ask', 'ask'])
    expect(await agent($, 'refactor it')).toContain('the sub-agent ran')
  })
}

test('always: what is told says the yes was given, the number, a copy, and what to do itself', ALWAYS, async ($, on) => {
  await session($, on)
  const text = await prompt($)
  for (const words of [
    'said yes beforehand',
    'work you would hand to a sub-agent, or that can run by itself',
    'without asking each time, up to 3 at once',
    'it works on a copy made for it, never the real folder',
    'Watch it, check its work and bring it back',
    'Do small things, and what needs the real folder, a sign-in or the local network, yourself',
  ]) {
    expect(text).toContain(words)
  }
  expect(text).not.toContain('only when the owner asked')
})

test('the guide says the yes was given only in always mode', ALWAYS, async ($, on) => {
  await session($, on)
  expect(said(await run($, 'airlock_guide'))).toContain('said yes beforehand')
  await slash($, 'context can')
  expect(said(await run($, 'airlock_guide'))).not.toContain('said yes beforehand')
})

test('always: an Agent call is sent back once; the same one again goes through', ALWAYS, async ($, on) => {
  const { spawned } = await session($, on)
  expect(await agent($, 'refactor it')).toContain(SENT_BACK)
  expect(spawned).toEqual([])
  expect(await agent($, 'refactor it')).toContain('the sub-agent ran')
  expect(await agent($, 'something else')).toContain(SENT_BACK)
  expect(await agent($, 'refactor it', 'my-writer')).toContain(SENT_BACK)
  expect(spawned).toEqual(['refactor it'])
})

test('always: agent types that only read go through', ALWAYS, async ($, on) => {
  const { spawned } = await session($, on)
  for (const type of ['Explore', 'Plan', 'claude-code-guide']) expect(await agent($, `look ${type}`, type)).toContain('the sub-agent ran')
  expect(spawned).toHaveLength(3)
})

for (const [why, o] of [
  ['not set up', { state: 'off' }],
  ['Docker is down', { state: 'down' }],
  ['the limit is reached', { state: 'busy' }],
  ['the folder has no commit to copy', { hasCommit: false }],
  ['the hook itself fails', { isGitMissing: true }],
] as const) {
  test(`always: when ${why}, the Agent call goes through`, ALWAYS, async ($, on) => {
    const { spawned } = await session($, on, o)
    expect(await agent($, 'refactor it')).toContain('the sub-agent ran')
    expect(spawned).toEqual(['refactor it'])
  })
}
