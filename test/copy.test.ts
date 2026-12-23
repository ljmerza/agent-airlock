// Sessions work on copies: what is handed to the command, which folders "always" starts without asking, what is said.
import { expect, mock, test } from 'claude-code/testing'
import type { Engine } from 'claude-code/testing'
import type { On } from 'claude-code'

import { engine, moving, run, said, tool, typed, yes } from './engine'
import { COPY, FAKE, ID, installFake, type FakeOptions } from './fake'

const PROJECT = '/tmp/project'
const MADE = '/home/me/airlock/old-aaaaaaaa'
const mode = (tellSessions: string, more: Record<string, string> = {}) => ({ options: { command: FAKE, tellSessions, ...more } })

async function session($: Engine, on: On, o: FakeOptions = {}) {
  const got = engine(on)
  const calls = installFake(on, { copies: [MADE], ...o })
  const clock = mock.clock(on)
  yes(on)
  on('tool.check', () => ({ decision: 'ask' as const }))
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  const ran = () => calls.filter((c) => c.argv[1] === 'run').at(-1)!.argv.slice(1)
  return { got, calls, clock, ran }
}
const check = async ($: Engine, input: Record<string, unknown>) =>
  (await $.tool.check({ tool: tool('airlock_start'), input: { task: 'x', ...input }, tool_use_id: 'toolu_check' })).decision
const start = ($: Engine, more: Record<string, unknown> = {}) => run($, 'airlock_start', { folder: PROJECT, task: 'x', ...more })

for (const name of ['off', 'can']) {
  test(`${name}: a copy is made unless copy is false`, mode(name), async ($, on) => {
    const { ran } = await session($, on)
    await start($)
    expect(ran()).toContain('--copy')
    await start($, { copy: false })
    expect(ran()).not.toContain('--copy')
  })
}

test('always: a copy is made even when asked not to', mode('always'), async ($, on) => {
  const { ran } = await session($, on)
  await start($, { copy: false })
  expect(ran()).toContain('--copy')
})

test('the copiesFolder option is handed over', mode('can', { copiesFolder: '/srv/copies' }), async ($, on) => {
  const { ran } = await session($, on)
  await start($)
  expect(ran().join(' ')).toContain('--copy --copies-dir /srv/copies')
})

test('always: the project folder and copies Airlock made start without asking', mode('always'), async ($, on) => {
  await session($, on)
  for (const input of [{ folder: PROJECT }, { folder: MADE }, { folder: PROJECT, read: [MADE] }, { folder: MADE, read: [] }, { folder: MADE, read: [MADE] }]) {
    expect(await check($, input), JSON.stringify(input)).toBe('allow')
  }
})

test('always: any other folder, to change or to read, asks', mode('always'), async ($, on) => {
  await session($, on)
  for (const input of [
    { folder: '/tmp/other' },
    { folder: `${PROJECT}/sub` },
    { folder: `${PROJECT}/../other` },
    { folder: '/tmp' },
    { folder: PROJECT, read: ['/tmp/docs'] },
    // A read is the real folder itself: the project's asks too.
    { folder: PROJECT, read: [PROJECT] },
    { folder: MADE, read: [PROJECT] },
    { folder: PROJECT, read: [MADE, PROJECT] },
    { folder: MADE, read: [PROJECT, '/tmp/docs'] },
    { folder: PROJECT, read: '/tmp/docs' },
    {},
  ]) {
    expect(await check($, input), JSON.stringify(input)).toBe('ask')
  }
})

test('always: when the copies can’t be listed, only the project folder goes without asking', mode('always'), async ($, on) => {
  await session($, on, { abort: ['copies'] })
  expect(await check($, { folder: MADE })).toBe('ask')
  expect(await check($, { folder: PROJECT })).toBe('allow')
})

test('off and can ask for the project folder too', mode('can'), async ($, on) => {
  await session($, on)
  expect(await check($, { folder: PROJECT })).toBe('ask')
})

test('the answer says where the copy is and how to bring the work back', mode('can'), async ($, on) => {
  await session($, on)
  const text = said(await start($))
  for (const words of [`in ${COPY}`, `it works on a copy: ${COPY}`, 'left behind, not in the copy: 2', 'airlock/11111111:airlock/11111111']) {
    expect(text).toContain(words)
  }
})

test('watch says it again at the end', mode('can'), async ($, on) => {
  const { clock } = await session($, on, { watches: [{ copyOf: PROJECT, exit: 0 }] })
  await start($)
  await clock.settle()
  const text = said(await moving(clock, run($, 'airlock_watch', { id: ID })))
  expect(text).toContain(`it works on a copy: ${COPY}`)
  expect(text).toContain(`git -C ${PROJECT} fetch --no-tags`)
})

test('the model has no tool for copies, and removing one in a shell asks', mode('always'), async ($, on) => {
  const got = engine(on)
  installFake(on)
  mock.clock(on)
  on('tool.check', () => ({ decision: 'allow' as const }))
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  expect(got.tools.filter((t) => t.includes('cop'))).toEqual([])
  const bash = async (command: string) => (await $.tool.check({ tool: 'Bash', input: { command }, tool_use_id: 't' })).decision
  expect(await bash('agent-airlock copies remove 11111111 --force')).toBe('ask')
  expect(await bash('agent-airlock copies clean --yes')).toBe('ask')
  expect(await bash('agent-airlock copies')).toBe('allow')
})

test('/airlock copies shows the list; clean runs only when the person types it', mode('can'), async ($, on) => {
  const { calls } = await session($, on)
  const slash = async (args: string, kind?: 'composer' | 'sdk') => (await $.command.run(typed(args, kind))).text ?? ''
  const ran = () => calls.filter((c) => c.argv[1] === 'copies').map((c) => c.argv.slice(2).join(' '))
  expect(await slash('copies')).toContain('its work is back')
  expect(await slash('copies clean', 'sdk')).toContain('only when you type it')
  expect(await slash('copies wipe')).toBe('Usage: /airlock copies [clean]')
  expect(ran()).toEqual([''])
  expect(await slash('copies clean')).toContain('Removed 1')
  expect(ran()).toEqual(['', 'clean --yes'])
})
