// The "always" mode's hook on the Agent tool: a call that doesn't only read is answered by an isolated session.
import { expect, mock, test } from 'claude-code/testing'
import type { Engine } from 'claude-code/testing'
import type { On, ToolCheckResult } from 'claude-code'

import { engine, run, said, typed, yes } from './engine'
import { COPY, FAKE, ID, installFake, type FakeOptions, type Script } from './fake'

const ALWAYS = { options: { command: FAKE, tellSessions: 'always', maxSessions: '3' } }
/** It does its work, says its report, and ends by itself. */
const FINISHED: Script = { exit: 0, finished: true, copyOf: '/tmp/project' }
const LET = 'Let this one through'
const NO = 'Don’t run it'

type Options = FakeOptions & {
  /** What the person picks when asked; absent, nobody can be asked. */
  answer?: string
  interactive?: boolean
  listing?: string
  verdict?: Partial<ToolCheckResult>
}

async function session($: Engine, on: On, o: Options = {}) {
  const got = engine(on)
  const calls = installFake(on, { watches: [FINISHED], ...o })
  const clock = mock.clock(on)
  yes(on)
  // A verdict given is the one on airlock_start; everything else is asked about.
  on('tool.check', (_$, e) => ({ decision: 'ask' as const, ...(e.tool === 'mcp__agent-airlock__airlock_start' ? o.verdict : {}) }))
  on('session.messages', () => ({ value: [{ role: 'user', content: [{ type: 'text', text: o.listing ?? '' }] }] }) as never)
  const asked: string[] = []
  on('tool.call', { tool: 'AskUserQuestion' }, (_$, e) => {
    const q = e.questions[0]?.question ?? ''
    asked.push(q)
    if (o.answer === undefined) return { deny: 'nobody is there' }
    return { result: { questions: e.questions, answers: { [q]: o.answer } } }
  })
  const submitted: string[] = []
  on('prompt.submit', (_$, e) => {
    submitted.push(e.text)
    return { text: e.text } as never
  })
  const spawned: string[] = []
  on('tool.run', { tool: 'Agent' }, (_$, e) => {
    spawned.push(e.prompt)
    return { result: 'the sub-agent ran' as never }
  })
  on('session.end', (_$, e) => ({ sessionId: e.sessionId }))
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: o.interactive ?? true })
  const ran = (what: string) => calls.filter((c) => c.argv[1] === what && c.argv[0] === FAKE)
  return { got, calls, clock, asked, spawned, submitted, ran }
}

let uses = 0
type Answer = { result?: Record<string, unknown>; deny?: string; context?: readonly string[] }
/** One call to the Agent tool, as the engine runs it once it was allowed; a foreground one unless said. */
const agent = ($: Engine, prompt: string, more: Record<string, unknown> = {}): Promise<Answer> => {
  uses += 1
  return $.tool.run({
    tool: 'Agent', tool_use_id: `toolu_call${1000 + uses}`, description: 'work', prompt, run_in_background: false, ...more,
  } as never) as Promise<never>
}
/** The clock moved on until the call is answered. */
async function through<T>(clock: { advance: (ms: number) => Promise<void> }, call: Promise<T>, seconds = 60): Promise<T> {
  let isOver = false
  void call.then(() => (isOver = true), () => (isOver = true))
  for (let i = 0; i < seconds && !isOver; i++) await clock.advance(1000)
  return call
}
const report = (a: Answer): string => {
  const content = a.result?.content as { text: string }[] | undefined
  return content?.[0]?.text ?? a.deny ?? JSON.stringify(a.result)
}

test('a call becomes an isolated session on a copy, with its task, and comes back with the report', ALWAYS, async ($, on) => {
  const { clock, ran, spawned, asked } = await session($, on)
  const a = await through(clock, agent($, 'refactor it'))
  expect(a.deny).toBeUndefined()
  expect(spawned).toEqual([])
  expect(asked).toEqual([])
  const [start] = ran('run')
  expect(start!.argv).toContain('--copy')
  expect(start!.argv.join(' ')).toContain('--folder /tmp/project')
  expect(start!.argv.join(' ')).toContain('--max 3')
  expect(start!.argv.join(' ')).toContain('--linger 1')
  expect(start!.stdin!.startsWith('refactor it\n')).toBe(true)
  for (const words of ['a copy', 'Commit', 'never push']) expect(start!.stdin).toContain(words)
  expect(a.result).toMatchObject({ status: 'completed', prompt: 'refactor it', canContinueAgent: false })
  const text = report(a)
  for (const words of ['isolated session', ID, 'The tests pass.', COPY, `git -C /tmp/project fetch --no-tags ${COPY}`]) expect(text).toContain(words)
  expect(text).not.toContain('NOT FINISHED')
})

test('the same call a second time is answered the same way, never let through', ALWAYS, async ($, on) => {
  const { clock, ran, spawned } = await session($, on)
  await through(clock, agent($, 'refactor it'))
  await through(clock, agent($, 'refactor it'))
  expect(ran('run')).toHaveLength(2)
  expect(spawned).toEqual([])
})

test('types that only read go through: by the listed tools, and by the names known now', ALWAYS, async ($, on) => {
  const listing = '- looker: looks (Tools: Read, Grep)\n- fixer: fixes (Tools: Read, Edit)'
  const { clock, ran, spawned } = await session($, on, { listing })
  for (const type of ['Explore', 'Plan', 'claude-code-guide', 'web-fetch', 'looker']) {
    await through(clock, agent($, `look ${type}`, { subagent_type: type }))
  }
  expect(spawned).toHaveLength(5)
  expect(ran('run')).toEqual([])
  await through(clock, agent($, 'fix', { subagent_type: 'fixer' }))
  expect(spawned).toHaveLength(5)
  expect(ran('run')).toHaveLength(1)
})

for (const tellSessions of ['off', 'can']) {
  test(`${tellSessions}: a call to the Agent tool goes through, and nothing is run`, { options: { command: FAKE, tellSessions } }, async ($, on) => {
    const { spawned, ran, got } = await session($, on)
    expect(said(await $.tool.run({ tool: 'Agent', tool_use_id: 't', description: 'w', prompt: 'refactor it' } as never) as never)).toContain('the sub-agent ran')
    expect(spawned).toEqual(['refactor it'])
    expect(ran('run')).toEqual([])
    expect(got.tools).not.toContain('airlock_wait')
  })
}

test('a background call is answered at once, and its report comes as a message', ALWAYS, async ($, on) => {
  let release = () => {}
  const hold = new Promise<void>((r) => (release = r))
  const { clock, submitted, spawned } = await session($, on, { watches: [{ ...FINISHED, hold }] })
  const a = await through(clock, agent($, 'refactor it', { run_in_background: undefined }))
  expect(a.result).toMatchObject({ status: 'async_launched', isAsync: true, description: 'work', prompt: 'refactor it' })
  expect(a.context!.join()).toContain(ID)
  expect(submitted).toEqual([])
  release()
  await clock.advance(3000)
  expect(submitted).toHaveLength(1)
  expect(submitted[0]).toContain('The tests pass.')
  expect(submitted[0]).toContain(COPY)
  expect(spawned).toEqual([])
})

test('where nobody is at the session (claude -p) a background call is waited for', ALWAYS, async ($, on) => {
  const { clock, submitted } = await session($, on, { interactive: false })
  const a = await through(clock, agent($, 'refactor it', { run_in_background: undefined }))
  expect(a.result).toMatchObject({ status: 'completed' })
  expect(submitted).toEqual([])
})

test('an agent’s own call is waited for: a message would not reach the agent', ALWAYS, async ($, on) => {
  const { clock } = await session($, on)
  const a = await through(clock, agent($, 'refactor it', { run_in_background: undefined, agentId: 'a1' }))
  expect(a.result).toMatchObject({ status: 'completed' })
})

test('several at once each get their own session’s answer', ALWAYS, async ($, on) => {
  const { clock, ran } = await session($, on)
  const all = await through(clock, Promise.all([agent($, 'one'), agent($, 'two'), agent($, 'three')]))
  expect(ran('run').map((c) => c.stdin!.split('\n')[0]).sort()).toEqual(['one', 'three', 'two'])
  for (const a of all) expect(report(a)).toContain('The tests pass.')
})

test('with several under way a status line says how far each is, and goes with them', ALWAYS, async ($, on) => {
  const status: (string | undefined)[] = []
  on('ui.status', (_$, e) => {
    status.push(e.text)
    return { value: undefined }
  })
  const { clock } = await session($, on)
  await through(clock, Promise.all([agent($, 'one', { description: 'first' }), agent($, 'two', { description: 'second' })]))
  expect(status.some((s) => s?.includes('first: ') && s.includes('second: '))).toBe(true)
  expect(status.at(-1)).toBeUndefined()
})

test('work that needs this machine: the owner is asked with Claude’s words; a yes lets that one through', { options: ALWAYS.options }, async ($, on) => {
  const { clock, asked, spawned, ran } = await session($, on, { answer: LET })
  await through(clock, agent($, 'Run the containers.\nOutside Airlock: it needs Docker'))
  expect(asked).toHaveLength(1)
  expect(asked[0]).toContain('it needs Docker')
  expect(spawned).toHaveLength(1)
  await through(clock, agent($, 'refactor it'))
  expect(spawned).toHaveLength(1)
  expect(ran('run')).toHaveLength(1)
})

for (const [what, answer] of [['says no', NO], ['says something else', 'not like that'], ['can’t be asked', undefined]] as const) {
  test(`work that needs this machine isn’t let through when the owner ${what}`, ALWAYS, async ($, on) => {
    const { clock, spawned, ran } = await session($, on, { answer })
    const a = await through(clock, agent($, 'x\nOutside Airlock: the home network'))
    expect(a.deny).toContain('Not run.')
    expect(spawned).toEqual([])
    expect(ran('run')).toEqual([])
  })
}

for (const [why, o, words] of [
  ['it isn’t set up', { state: 'off' }, 'Agent Airlock is off'],
  ['Docker is down', { state: 'down' }, 'Docker isn’t answering'],
  ['there is no commit to copy', { hasCommit: false }, 'top of a git repository'],
  ['the rules deny airlock_start', { verdict: { decision: 'deny', reason: 'no', rule: 'x' } }, 'rules deny airlock_start'],
] as [string, Options, string][]) {
  test(`when ${why}, the owner is asked with the reason; a yes lets it through`, ALWAYS, async ($, on) => {
    const { clock, asked, spawned } = await session($, on, { ...o, answer: LET })
    await through(clock, agent($, 'refactor it'))
    expect(asked[0]).toContain(words)
    expect(spawned).toEqual(['refactor it'])
  })

  test(`when ${why} and nobody can be asked, it isn’t let through`, ALWAYS, async ($, on) => {
    const { clock, spawned } = await session($, on, o)
    const a = await through(clock, agent($, 'refactor it'))
    expect(a.deny).toContain('Not run.')
    expect(a.deny).toContain(words)
    expect(spawned).toEqual([])
  })
}

test('a start that fails after all is put to the owner, and a call let through keeps no row of ours', ALWAYS, async ($, on) => {
  let kept: unknown
  on('state.set', (_$, e, next) => {
    if (e.key === 'answers') kept = e.value
    return next(e)
  })
  const { clock, asked, spawned } = await session($, on, { runFails: true, answer: LET })
  await through(clock, agent($, 'refactor it'))
  expect(asked[0]).toContain('container didn’t start')
  expect(spawned).toEqual(['refactor it'])
  expect((kept as { value: unknown[] }).value).toEqual([])
})

test('when the hook fails, the call isn’t lost: the owner is asked', ALWAYS, async ($, on) => {
  const { clock, asked, spawned } = await session($, on, { isGitMissing: true, answer: LET })
  await through(clock, agent($, 'refactor it'))
  expect(asked).toHaveLength(1)
  expect(spawned).toEqual(['refactor it'])
})

test('over the limit it waits for a place, says so, and then starts', ALWAYS, async ($, on) => {
  const { clock, got, ran, asked } = await session($, on, { fullFor: 3 })
  const a = await through(clock, agent($, 'refactor it'))
  expect(got.toasts.join()).toContain('waits for a place')
  expect(asked).toEqual([])
  expect(ran('run')).toHaveLength(1)
  expect(report(a)).toContain('The tests pass.')
})

test('one that waits for a place can be given up', ALWAYS, async ($, on) => {
  const { clock, got, ran, submitted, spawned } = await session($, on, { fullFor: 1000 })
  const a = await through(clock, agent($, 'refactor it', { run_in_background: undefined }))
  expect(a.result).toMatchObject({ status: 'async_launched' })
  const name = a.result!.agentId as string
  expect(got.toasts.join()).toContain(`/airlock stop ${name}`)
  expect((await $.command.run(typed('status'))).text).toContain(`waits for a place: work (/airlock stop ${name} gives it up)`)
  expect((await $.command.run(typed(`stop ${name}`))).text).toContain('Given up')
  await clock.advance(20_000)
  expect(submitted.join()).toContain('given up')
  expect(ran('run')).toEqual([])
  expect(spawned).toEqual([])
})

for (const [what, script, words] of [
  ['its time ran out', { exit: 11 }, 'its time ran out'],
  ['its container ended', { exit: 12 }, 'ended without being stopped'],
  ['it was stopped before it finished', { exit: 0 }, 'stopped before it finished'],
] as [string, Script, string][]) {
  test(`never a success that wasn’t one: ${what}`, ALWAYS, async ($, on) => {
    const { clock } = await session($, on, { watches: [script] })
    const text = report(await through(clock, agent($, 'refactor it')))
    expect(text.split('\n')[0]).toContain('NOT FINISHED')
    expect(text).toContain(words)
  })
}

test('a finding of the end check is in the answer', ALWAYS, async ($, on) => {
  const { clock } = await session($, on, { watches: [{ ...FINISHED, exit: 10 }] })
  const text = report(await through(clock, agent($, 'refactor it')))
  expect(text).toContain('THE END CHECK FOUND SOMETHING')
  expect(text).toContain('.github/workflows/ci.yml')
})

test('a question from inside stops it, and the question is the answer', ALWAYS, async ($, on) => {
  const waiting = { for: 'answer' as const, menu: { ref: 'm', question: 'Allow it to run git push?', choices: [{ caption: 'Yes' }, { caption: 'No' }] } }
  let release = () => {}
  const hold = new Promise<void>((r) => (release = r))
  const { clock, ran } = await session($, on, { watches: [{ waiting, thenEnds: true, hold, exit: 0, steps: [] }] })
  const call = agent($, 'refactor it')
  await clock.advance(3000)
  expect(ran('stop')).toHaveLength(1)
  release()
  const text = report(await through(clock, call))
  expect(ran('stop').map((c) => c.argv[2])).toEqual([ID])
  expect(text).toContain('NOT FINISHED')
  expect(text).toContain('Allow it to run git push?')
  expect(text).toContain('2. No')
})

test('one that can’t be followed is stopped, and said not to be known', ALWAYS, async ($, on) => {
  const { clock, ran } = await session($, on, { watches: [{ exit: 1, why: 'The session’s record is gone.' }] })
  const text = report(await through(clock, agent($, 'refactor it')))
  expect(ran('watch')).toHaveLength(3)
  expect(ran('stop')).toHaveLength(1)
  expect(text).toContain('may not have finished')
})

test('Docker silent for long ends no session: it is followed again until Docker answers', ALWAYS, async ($, on) => {
  const silent: Script = { exit: 1 }
  const { clock, ran } = await session($, on, { watches: [silent, silent, silent, silent, silent, FINISHED] })
  const text = report(await through(clock, agent($, 'refactor it'), 120))
  expect(ran('stop')).toEqual([])
  expect(ran('watch')).toHaveLength(6)
  expect(text).toContain('The tests pass.')
  expect(text).not.toContain('NOT FINISHED')
})

test('the end of the session stops an answering one, and says nothing of it', ALWAYS, async ($, on) => {
  let release = () => {}
  const hold = new Promise<void>((r) => (release = r))
  const { clock, calls, submitted } = await session($, on, { watches: [{ ...FINISHED, hold }] })
  await through(clock, agent($, 'refactor it', { run_in_background: undefined }))
  await $.session.end({ reason: 'clear', sessionId: 'session-1', resume: {} } as never)
  const left = calls.filter((c) => c.argv[0] === 'sh' && c.argv[2]!.includes('"$1" stop "$2"'))
  expect(left.map((c) => c.argv.slice(-2))).toEqual([[FAKE, ID]])
  release()
  await clock.advance(3000)
  expect(submitted).toEqual([])
})

test('a watchdog stands beside each one, and is ended with it', ALWAYS, async ($, on) => {
  const { clock, calls } = await session($, on)
  await through(clock, agent($, 'refactor it'))
  const dog = calls.find((c) => c.argv[0] === 'sh')!
  expect(dog.argv[2]).toContain('kill -0')
  expect(dog.argv.slice(-2)).toEqual([FAKE, ID])
  expect(calls.filter((c) => c.argv[0] === 'kill').map((c) => c.argv[1])).toEqual(['4242'])
})

test('always: tell and stop don’t ask for an answering session', ALWAYS, async ($, on) => {
  const { clock } = await session($, on)
  await through(clock, agent($, 'refactor it'))
  const r = await $.tool.check({ tool: 'mcp__agent-airlock__airlock_stop', input: { id: ID }, tool_use_id: 'x' })
  expect(r.decision).toBe('allow')
  await run($, 'airlock_status')
})
