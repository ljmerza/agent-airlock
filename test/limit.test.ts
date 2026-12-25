// The `maxSessions` option and `/airlock limit`.
import { expect, mock, test } from 'claude-code/testing'
import type { Engine } from 'claude-code/testing'
import type { On } from 'claude-code'

import { engine, run, said, typed } from './engine'
import { FAKE, installFake, type FakeOptions } from './fake'

const UNSET = { options: { command: FAKE } }
const THREE = { options: { command: FAKE, maxSessions: '3' } }

async function session($: Engine, on: On, o: FakeOptions = {}) {
  engine(on)
  const calls = installFake(on, o)
  const clock = mock.clock(on)
  const sets: { key: string; value: unknown }[] = []
  on('config.set', (_$, e) => {
    sets.push({ key: e.key, value: e.value })
    return { value: e.value }
  })
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  const argv = (what: string) => calls.filter((c) => c.argv[1] === what).at(-1)?.argv.slice(1)
  return { calls, clock, sets, argv }
}
const slash = async ($: Engine, args: string, kind?: 'composer' | 'sdk' | 'bridge') => (await $.command.run(typed(args, kind))).text ?? ''

async function paneText($: Engine) {
  const ui = await $.ui.mount({
    plugin: 'agent-airlock',
    component: 'Pane',
    requestId: 'agent-airlock',
    surface: 'terminal',
    props: { title: 'Agent Airlock', isFocused: false, bodyColumns: 100, placement: 'dock', scroll: { offset: 0, bodyRows: 30 }, view: {} },
  })
  const found = await ui.find({ type: 'Text', text: /at once|No limit/ })
  await ui.unmount()
  return found?.text
}

test('the option is handed to run, status and guide with --max', THREE, async ($, on) => {
  const { argv } = await session($, on)
  expect(said(await run($, 'airlock_status'))).toContain('at a time: 3')
  expect(argv('status')).toEqual(['status', '--max', '3'])
  await run($, 'airlock_guide')
  expect(argv('guide')).toEqual(['guide', '--max', '3'])
  await run($, 'airlock_start', { folder: '/tmp/copy', task: 'x' })
  expect(argv('run')).toEqual(['run', '--folder', '/tmp/copy', '--max', '3', '--copy', '--json'])
})

for (const maxSessions of ['not set', '2']) {
  test(`with maxSessions "${maxSessions}" nothing is handed over: the command’s own limit holds`, { options: { command: FAKE, maxSessions } }, async ($, on) => {
    const { argv } = await session($, on, { limit: '5' })
    await run($, 'airlock_start', { folder: '/tmp/copy', task: 'x' })
    expect(argv('run')).toEqual(['run', '--folder', '/tmp/copy', '--copy', '--json'])
    expect(argv('status')).toEqual(['status'])
    expect(await slash($, 'limit')).toBe('Isolated sessions at once: 5 (the command’s own limit; the mod’s maxSessions isn’t set).')
    expect(await paneText($)).toBe('At most 5 at once.')
  })
}

test('the pane says the number in force', THREE, async ($, on) => {
  const { clock } = await session($, on)
  await run($, 'airlock_start', { folder: '/tmp/copy', task: 'x' })
  await clock.settle()
  expect(await paneText($)).toBe('At most 3 at once.')
})

test('the pane says the command’s number when the option isn’t set', UNSET, async ($, on) => {
  const { clock } = await session($, on, { limit: 'unlimited', watches: [{ exit: 1 }] })
  await run($, 'airlock_start', { folder: '/tmp/copy', task: 'x' })
  await clock.settle()
  expect(await paneText($)).toBe('No limit on sessions at once.')
})

test('/airlock limit says the option’s number and that it wins', THREE, async ($, on) => {
  await session($, on)
  const text = await slash($, 'limit')
  expect(text).toContain('At most 3 at once')
  expect(text).toContain('wins over “agent-airlock limit”')
})

test('/airlock limit 3 typed by the person sets the option, and the next start goes by it', UNSET, async ($, on) => {
  const { sets, argv, calls } = await session($, on)
  expect(await slash($, 'limit 3')).toContain('At most 3 at once, from now on')
  expect(sets).toEqual([{ key: 'agent-airlock.maxSessions', value: '3' }])
  await run($, 'airlock_start', { folder: '/tmp/copy', task: 'x' })
  expect(argv('run')).toContain('--max')
  // The command's own limit, the terminal's, is left as it is.
  expect(calls.filter((c) => c.argv[1] === 'limit' && c.argv.length > 2)).toHaveLength(0)
})

test('/airlock limit <n> not typed by the person, or with another word, changes nothing', THREE, async ($, on) => {
  const { sets } = await session($, on)
  expect(await slash($, 'limit 10', 'sdk')).toContain('only when you type it')
  expect(await slash($, 'limit 2')).toBe('Usage: /airlock limit [1|3|5|10|unlimited]')
  expect(sets).toHaveLength(0)
})

test('lowering it stops nothing that runs', THREE, async ($, on) => {
  const { calls, clock } = await session($, on, { state: 'busy' })
  await run($, 'airlock_start', { folder: '/tmp/copy', task: 'x' })
  await clock.settle()
  expect(await slash($, 'limit 1')).toContain('What already runs keeps running')
  await clock.advance(60_000)
  expect(calls.filter((c) => c.argv[1] === 'stop')).toHaveLength(0)
})

test('no tool sets the limit', THREE, async ($, on) => {
  const got = engine(on)
  installFake(on)
  mock.clock(on)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  expect(got.tools.filter((t) => /limit|max|config/.test(t))).toHaveLength(0)
})

test('/airlock internet off typed by the person is kept by the command, for starts from a terminal too', UNSET, async ($, on) => {
  const { argv } = await session($, on)
  expect(await slash($, 'internet off')).toBe('Internet for isolated sessions: off.')
  expect(argv('internet')).toEqual(['internet', 'off'])
  expect(await slash($, 'internet')).toBe('Internet for isolated sessions: on.')
  expect(argv('internet')).toEqual(['internet'])
  expect(await slash($, 'internet maybe')).toBe('Usage: /airlock internet [on|off]')
})

test('/airlock internet on is for the person alone', UNSET, async ($, on) => {
  const { calls } = await session($, on)
  expect(await slash($, 'internet on', 'sdk')).toContain('only when you type it yourself')
  expect(calls.filter((c) => c.argv[1] === 'internet')).toHaveLength(0)
})
