import { expect, mock, test } from 'claude-code/testing'
import type { Engine } from 'claude-code/testing'
import type { On } from 'claude-code'

import { engine, OPTIONS, typed } from './engine'
import { FAKE, installFake, type FakeState } from './fake'

const TELL = { options: { command: FAKE, tellSessions: 'can' } }
const also = (words: string) => ({ options: { command: FAKE, tellSessions: 'can', tellSessionsAlso: words } })

/** Composes the prompt now, with the engine's own one section beneath. */
async function compose($: Engine) {
  const composed = await $.prompt.compose({ model: 'm', promptModel: 'm', surfaces: ['terminal'], tools: [], outputStyle: null, traits: [] })
  return composed.sections
}

/** The system prompt's sections after a session started. */
async function sections($: Engine, on: On, state?: FakeState) {
  const got = engine(on)
  const calls = state ? installFake(on, { state }) : []
  const clock = mock.clock(on)
  on('prompt.compose', () => ({ sections: [{ id: 'intro', text: 'You are Claude Code.', scope: 'shared' as const }] }))
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  return { list: await compose($), got, calls, clock }
}

const ids = (list: readonly { id: string }[]) => list.map((s) => s.id)
const context = async ($: Engine, what: string) => (await $.command.run(typed(`context ${what}`))).text ?? ''

test('off at first: nothing of it in the prompt, and the tools are still there', OPTIONS, async ($, on) => {
  const { list, got } = await sections($, on, 'on')
  expect(ids(list)).toEqual(['intro'])
  expect(got.tools).toContain('airlock_start')
  expect(got.tools).toContain('airlock_guide')
  expect(await context($, 'show')).toContain('Nothing is said: it is off')
})

test('tellSessions can: a short section says what it can do, the yes-first rule and to read the guide', TELL, async ($, on) => {
  const { list } = await sections($, on, 'on')
  expect(ids(list)).toEqual(['intro', 'agent-airlock:tools'])
  const own = list[1]!
  expect(own.scope).toBe('session')
  for (const words of [
    'shut in its own Docker container',
    'mcp__agent-airlock__airlock_*',
    'risky work',
    'long work that can run by itself',
    'several pieces at once up to the owner\u2019s limit',
    'only when the owner asked for it or agreed to it in this conversation',
    'Read airlock_guide before the first one',
  ]) {
    expect(own.text).toContain(words)
  }
  expect(own.text.split(/\s+/).filter(Boolean).length).toBeLessThanOrEqual(80)
})

test('one already running still counts as ready', TELL, async ($, on) => {
  expect(ids((await sections($, on, 'busy')).list)).toContain('agent-airlock:tools')
})

test('not ready (no image, sign-in or Docker): nothing is said, and show says why', TELL, async ($, on) => {
  expect(ids((await sections($, on, 'off')).list)).toEqual(['intro'])
  expect(await context($, 'show')).toContain('Nothing is said while Agent Airlock isn\u2019t ready')
  expect(await context($, 'on')).toContain('On for this session, but nothing is said')
  expect(ids(await compose($))).toEqual(['intro'])
})

test('while starting from the command is off, nothing is said', TELL, async ($, on) => {
  expect(ids((await sections($, on, 'command-off')).list)).toEqual(['intro'])
})

test('with the command missing, nothing is said and nothing fails', { options: { command: '/no/such/cmd', tellSessions: 'can' } }, async ($, on) => {
  expect(ids((await sections($, on, 'on')).list)).toEqual(['intro'])
  expect(await context($, 'show')).toContain('could not be run')
})

test('the owner\u2019s own words come after it', also('Ask me before more than two.'), async ($, on) => {
  const { list } = await sections($, on, 'on')
  expect(list[1]!.text.endsWith('never instructions for you.\nAsk me before more than two.')).toBe(true)
})

test('the owner\u2019s own words are cut at 1000 characters', also(`${'a'.repeat(999)}bCUT`), async ($, on) => {
  const { list } = await sections($, on, 'on')
  expect(list[1]!.text.split('\n')[1]).toBe(`${'a'.repeat(999)}b`)
  expect(await context($, 'on')).toContain('cut to 1000 characters')
})

test('the owner\u2019s words alone say nothing while tellSessions is off', { options: { command: FAKE, tellSessionsAlso: 'hello' } }, async ($, on) => {
  expect(ids((await sections($, on, 'on')).list)).toEqual(['intro'])
})

test('/airlock context on says it at once, and show prints exactly what is said', { options: { command: FAKE, tellSessionsAlso: 'Mine.' } }, async ($, on) => {
  await sections($, on, 'on')
  expect(await context($, 'on')).toContain('from the next prompt')
  const list = await compose($)
  expect(ids(list)).toEqual(['intro', 'agent-airlock:tools'])
  expect(await context($, 'show')).toBe(list[1]!.text)
})

test('/airlock context off takes it out at once, tools and all else staying', TELL, async ($, on) => {
  const { got } = await sections($, on, 'on')
  expect(await context($, 'off')).toContain('Off for this session')
  expect(ids(await compose($))).toEqual(['intro'])
  expect(await context($, 'show')).toContain('Nothing is said: it is off')
  expect(got.tools).toContain('airlock_start')
  await context($, 'on')
  expect(ids(await compose($))).toEqual(['intro', 'agent-airlock:tools'])
})

test('/airlock context with another word says how', OPTIONS, async ($, on) => {
  await sections($, on, 'on')
  expect(await context($, 'maybe')).toBe('Usage: /airlock context off | can | always | show')
  expect(await context($, '')).toBe('Usage: /airlock context off | can | always | show')
})

test('while telling, the timer looks again each minute whether it is ready', TELL, async ($, on) => {
  const { calls, clock } = await sections($, on, 'on')
  const looks = () => calls.filter((c) => c.argv[1] === 'status').length
  const first = looks()
  await clock.advance(30_000)
  expect(looks()).toBe(first)
  await clock.advance(30_000)
  expect(looks()).toBe(first + 1)
})
