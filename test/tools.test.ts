import { expect, mock, test } from 'claude-code/testing'

import { engine, MISSING, OPTIONS, run, said } from './engine'
import { FAKE, ID, installFake } from './fake'

test('session start registers the six tools and the command', OPTIONS, async ($, on) => {
  const got = engine(on)
  installFake(on)
  mock.clock(on)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  expect([...got.tools].sort()).toEqual(['isolated_guide', 'isolated_start', 'isolated_status', 'isolated_stop', 'isolated_tell', 'isolated_watch'])
  expect(got.commands).toEqual(['isolated'])
})

test('isolated_status says what the command says, run as the configured command', OPTIONS, async ($, on) => {
  engine(on)
  const calls = installFake(on)
  mock.clock(on)
  expect(said(await run($, 'isolated_status'))).toContain('Isolated sessions: on')
  expect(calls.at(-1)?.argv).toEqual([FAKE, 'isolated', 'status'])
})

test('isolated_guide hands over the guide, and says to use the tools, never the shell commands', OPTIONS, async ($, on) => {
  engine(on)
  installFake(on, { state: 'busy' })
  mock.clock(on)
  const r = said(await run($, 'isolated_guide'))
  expect(r).toContain(`A start won’t go now. One already runs`)
  expect(r).toContain('ISOLATED AGENTS: HOW TO USE ONE')
  expect(r).toContain('isolated_start')
  expect(r).toContain(`never ${FAKE} isolated run, tell or stop in a shell`)
})

test('isolated_start runs the command with the task on stdin, opens the pane, then follows it', OPTIONS, async ($, on) => {
  const got = engine(on)
  const calls = installFake(on)
  const clock = mock.clock(on)
  const task = 'Fix the failing tests. Change only src/.'
  const r = await run($, 'isolated_start', { folder: '/tmp/copy', task, minutes: 45, read: ['/tmp/docs'] })
  expect(r.deny).toBeUndefined()
  expect(said(r)).toContain(`Started isolated session ${ID} in /tmp/copy`)
  expect(said(r)).toContain('The pane shows it live.')
  const started = calls.find((c) => c.argv[2] === 'run')
  expect(started?.argv).toEqual([FAKE, 'isolated', 'run', '--folder', '/tmp/copy', '--read', '/tmp/docs', '--minutes', '45', '--json'])
  expect(started?.stdin).toBe(task)
  expect(started?.argv.join(' ')).not.toContain('Fix the failing')
  expect(got.panes).toEqual(['isolated-session'])
  // Following is work that outlives the call: it starts from the clock, not inside the tool call.
  expect(calls.filter((c) => c.argv[2] === 'watch')).toHaveLength(0)
  await clock.settle()
  expect(calls.filter((c) => c.argv.join(' ') === `${FAKE} isolated watch ${ID} --json`)).toHaveLength(1)
})

test('isolated_start where the pane cannot be shown says so and points to /isolated watch', OPTIONS, async ($, on) => {
  engine(on, { open: 'unplaced' })
  installFake(on)
  mock.clock(on)
  const r = said(await run($, 'isolated_start', { folder: '/tmp/copy', task: 'x' }))
  expect(r).toContain(`Started isolated session ${ID}`)
  expect(r).toContain('The pane isn’t shown now (narrow)')
  expect(r).toContain('/isolated watch')
})

test('isolated_start where the pane is refused still reports the start', OPTIONS, async ($, on) => {
  engine(on, { open: 'refused' })
  installFake(on)
  mock.clock(on)
  const r = await run($, 'isolated_start', { folder: '/tmp/copy', task: 'x' })
  expect(r.deny).toBeUndefined()
  expect(said(r)).toContain(`Started isolated session ${ID}`)
  expect(said(r)).toContain('The pane couldn’t open')
  expect(said(r)).toContain('/isolated watch')
})

test('isolated_start refused by the server: its words, no pane, no retry', OPTIONS, async ($, on) => {
  const got = engine(on)
  const calls = installFake(on, { state: 'busy' })
  mock.clock(on)
  const r = await run($, 'isolated_start', { folder: '/tmp/copy', task: 'x' })
  expect(r.deny).toContain('The isolated session did not start.')
  expect(r.deny).toContain('One isolated session at a time')
  expect(got.panes).toEqual([])
  expect(calls.filter((c) => c.argv[2] === 'run')).toHaveLength(1)
})

test('isolated_start while isolated sessions are off', OPTIONS, async ($, on) => {
  engine(on)
  installFake(on, { state: 'off' })
  mock.clock(on)
  expect((await run($, 'isolated_start', { folder: '/tmp/copy', task: 'x' })).deny).toContain('Isolated sessions are off on this server')
})

test('a daemon that is down is not "the server refused"', OPTIONS, async ($, on) => {
  engine(on)
  installFake(on, { state: 'down' })
  mock.clock(on)
  const r = (await run($, 'isolated_stop', { id: ID })).deny ?? ''
  expect(r).toContain('The daemon isn’t answering')
  expect(r).not.toContain('refused')
})

test('isolated_tell sends the message on stdin, waiting long enough for the command’s own retries', OPTIONS, async ($, on) => {
  engine(on)
  const calls = installFake(on)
  mock.clock(on)
  expect(said(await run($, 'isolated_tell', { id: ID, message: '2' }))).toBe('Sent.')
  expect(calls.at(-1)?.argv).toEqual([FAKE, 'isolated', 'tell', ID])
  expect(calls.at(-1)?.stdin).toBe('2')
  expect(calls.at(-1)?.timeoutMs).toBeGreaterThanOrEqual(150_000)
  expect((await run($, 'isolated_tell', { id: 'nope', message: 'hi' })).deny).toContain('That isn’t a session')
})

for (const [name, args] of [
  ['isolated_tell', { id: ID, message: 'hi' }],
  ['isolated_start', { folder: '/tmp/copy', task: 'x' }],
  ['isolated_stop', { id: ID }],
] as const) {
  test(`${name} that times out says it may have gone through, not that the command is missing`, OPTIONS, async ($, on) => {
    engine(on)
    installFake(on, { hang: ['tell', 'run', 'stop'] })
    mock.clock(on)
    const r = (await run($, name, args)).deny ?? ''
    expect(r).toContain('may still have gone through')
    expect(r).toContain('isolated_status')
    expect(r).not.toContain('could not be run')
  })
}

test('isolated_stop stops it; a wrong id is refused', OPTIONS, async ($, on) => {
  engine(on)
  const calls = installFake(on)
  mock.clock(on)
  expect(said(await run($, 'isolated_stop', { id: ID }))).toBe('Stopped. Its container is gone.')
  expect(calls.at(-1)?.argv).toEqual([FAKE, 'isolated', 'stop', ID])
  expect((await run($, 'isolated_stop', { id: 'nope' })).deny).toContain('That isn’t a session')
})

test('a missing command: clear words for every tool, one try each', MISSING, async ($, on) => {
  engine(on)
  const calls = installFake(on)
  mock.clock(on)
  for (const [name, args] of [
    ['isolated_status', {}],
    ['isolated_guide', {}],
    ['isolated_start', { folder: '/tmp/copy', task: 'x' }],
    ['isolated_tell', { id: ID, message: 'hi' }],
    ['isolated_stop', { id: ID }],
  ] as const) {
    expect((await run($, name, args)).deny).toContain('The isolated-session command “/no/such/cmd” could not be run')
  }
  expect(calls).toHaveLength(5)
})

test('a timeout told only by the time it took (no "timed out" in the error) is still a timeout', OPTIONS, async ($, on) => {
  engine(on)
  const clock = mock.clock(on)
  installFake(on, { hangQuietly: ['tell'], clock })
  const pending = run($, 'isolated_tell', { id: ID, message: 'hi' })
  await clock.advance(150_000)
  const r = (await pending).deny ?? ''
  expect(r).toContain('may still have gone through')
  expect(r).not.toContain('could not be run')
})

test('Esc while a start waits: it stopped waiting, and the session may still be starting', OPTIONS, async ($, on) => {
  engine(on)
  installFake(on, { abort: ['run'] })
  mock.clock(on)
  const r = (await run($, 'isolated_start', { folder: '/tmp/copy', task: 'x' })).deny ?? ''
  expect(r).toContain('stopped waiting')
  expect(r).toContain('may still be starting')
  expect(r).toContain('isolated_status')
  expect(r).not.toContain('could not be run')
})
