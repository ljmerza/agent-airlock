import { expect, mock, test } from 'claude-code/testing'

import { engine, OPTIONS, typed } from './engine'
import { FAKE, ID, installFake } from './fake'

test('/isolated and /isolated status say what the command says', OPTIONS, async ($, on) => {
  engine(on)
  installFake(on)
  mock.clock(on)
  expect((await $.command.run(typed('status'))).text).toContain('Isolated sessions: on; image built')
  expect((await $.command.run(typed(''))).text).toContain('Isolated sessions: on; image built')
})

test('/isolated watch opens the pane; with an id it follows that one', OPTIONS, async ($, on) => {
  const got = engine(on)
  const calls = installFake(on, { watchExit: 1 })
  const clock = mock.clock(on)
  expect((await $.command.run(typed('watch'))).text).toContain('No isolated session is followed here yet')
  expect(got.panes).toEqual(['isolated-session'])
  expect((await $.command.run(typed(`watch ${ID}`))).text).toBe(`Showing isolated session ${ID}.`)
  await clock.settle()
  expect(calls.some((c) => c.argv.join(' ') === `${FAKE} isolated watch ${ID} --json`)).toBe(true)
})

test('/isolated stop <id> stops it; without an id it says how', OPTIONS, async ($, on) => {
  engine(on)
  const calls = installFake(on)
  mock.clock(on)
  expect((await $.command.run(typed(`stop ${ID}`))).text).toBe('Stopped. Its container is gone.')
  expect(calls.at(-1)?.argv).toEqual([FAKE, 'isolated', 'stop', ID])
  expect((await $.command.run(typed('stop'))).text).toBe('Usage: /isolated stop <id>')
  expect((await $.command.run(typed('stop nope'))).text).toContain('The server refused: fake-cmd: That isn’t a session')
  expect((await $.command.run(typed('frobnicate'))).text).toBe('Usage: /isolated status | watch [id] | stop <id>')
})

test('/isolated with a missing command says so', { options: { command: '/no/such/cmd' } }, async ($, on) => {
  engine(on)
  installFake(on)
  mock.clock(on)
  expect((await $.command.run(typed('status'))).text).toContain('could not be run')
  expect((await $.command.run(typed(`stop ${ID}`))).text).toContain('could not be run')
})
