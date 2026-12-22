import { expect, mock, test } from 'claude-code/testing'

import { engine, MISSING, OPTIONS, typed } from './engine'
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
  const calls = installFake(on, { watches: [{ exit: 1 }] })
  const clock = mock.clock(on)
  expect((await $.command.run(typed('watch'))).text).toContain('No isolated session is followed here yet')
  expect(got.panes).toEqual(['isolated-session'])
  expect((await $.command.run(typed(`watch ${ID}`))).text).toContain(`isolated session ${ID}`)
  await clock.settle()
  expect(calls.some((c) => c.argv.join(' ') === `${FAKE} isolated watch ${ID} --json`)).toBe(true)
})

test('/isolated stop <id> typed by the person stops it; without an id it says how', OPTIONS, async ($, on) => {
  engine(on)
  const calls = installFake(on)
  mock.clock(on)
  expect((await $.command.run(typed(`stop ${ID}`))).text).toBe('Stopped. Its container is gone.')
  expect(calls.at(-1)?.argv).toEqual([FAKE, 'isolated', 'stop', ID])
  expect((await $.command.run(typed('stop'))).text).toBe('Usage: /isolated stop <id>')
  expect((await $.command.run(typed('stop nope'))).text).toContain('That isn’t a session')
  expect((await $.command.run(typed('frobnicate'))).text).toBe('Usage: /isolated status | watch [id] | stop <id>')
})

test('/isolated stop not typed by the person stops nothing', OPTIONS, async ($, on) => {
  engine(on)
  const calls = installFake(on)
  mock.clock(on)
  const r = await $.command.run(typed(`stop ${ID}`, 'sdk'))
  expect(r.text).toContain('only when you type it')
  expect(calls.filter((c) => c.argv[2] === 'stop')).toHaveLength(0)
})

test('/isolated with a missing command says so', MISSING, async ($, on) => {
  engine(on)
  installFake(on)
  mock.clock(on)
  expect((await $.command.run(typed('status'))).text).toContain('could not be run')
  expect((await $.command.run(typed(`stop ${ID}`))).text).toContain('could not be run')
})

test('with no command option, the mod\u2019s own bin/isolated-sessions is run', { options: {} }, async ($, on) => {
  engine(on)
  const argvs: (readonly string[])[] = []
  on('process.run', (_$, e) => {
    argvs.push(e.argv)
    return { value: { exitCode: 0, stdout: 'ok\n', stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }
  })
  mock.clock(on)
  await $.command.run(typed('status'))
  expect(argvs[0]?.[0]?.endsWith('/bin/isolated-sessions')).toBe(true)
  expect(argvs[0]?.slice(1)).toEqual(['isolated', 'status'])
})
