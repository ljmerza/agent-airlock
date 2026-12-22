import { expect, mock, test } from 'claude-code/testing'
import type { Engine } from 'claude-code/testing'
import type { On } from 'claude-code'

import { engine, OPTIONS } from './engine'
import { installFake, type FakeState } from './fake'

/** The system prompt's sections after a session started, with the engine's own one beneath. */
async function sections($: Engine, on: On, state?: FakeState) {
  engine(on)
  if (state) installFake(on, { state })
  mock.clock(on)
  on('prompt.compose', () => ({ sections: [{ id: 'intro', text: 'You are Claude Code.', scope: 'shared' as const }] }))
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  const composed = await $.prompt.compose({ model: 'm', promptModel: 'm', surfaces: ['terminal'], tools: [], outputStyle: null, traits: [] })
  return composed.sections
}

test('while isolated sessions and starting from this command are on, a short section names the tools and the yes-first rule', OPTIONS, async ($, on) => {
  const list = await sections($, on, 'on')
  expect(list.map((s) => s.id)).toEqual(['intro', 'isolated-sessions:tools'])
  const own = list[1]!
  expect(own.scope).toBe('session')
  expect(own.text).toContain('isolated_start')
  expect(own.text).toContain('only when the owner asked for it or agreed to it in this conversation')
  expect(own.text).toContain('never the real folder')
  expect(own.text.split(/\s+/).filter(Boolean).length).toBeLessThanOrEqual(80)
})

test('one already running still counts as on', OPTIONS, async ($, on) => {
  expect((await sections($, on, 'busy')).map((s) => s.id)).toContain('isolated-sessions:tools')
})

test('while starting from this command is off, no section', OPTIONS, async ($, on) => {
  expect((await sections($, on, 'command-off')).map((s) => s.id)).toEqual(['intro'])
})

test('while they are off, no section', OPTIONS, async ($, on) => {
  expect((await sections($, on, 'off')).map((s) => s.id)).toEqual(['intro'])
})

test('with the command missing, no section and no failure', { options: { command: '/no/such/cmd' } }, async ($, on) => {
  expect((await sections($, on, 'on')).map((s) => s.id)).toEqual(['intro'])
})
