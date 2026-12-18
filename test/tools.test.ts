import { expect, mock, test } from 'claude-code/testing'

import { engine, OPTIONS, said, tool, yes } from './engine'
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
  const r = await $.tool.call({ tool: tool('isolated_status') })
  expect(said(r)).toContain('Isolated sessions: on')
  expect(calls.at(-1)?.argv).toEqual([FAKE, 'isolated', 'status'])
})

test('isolated_guide hands over the guide and whether a start would go', OPTIONS, async ($, on) => {
  engine(on)
  installFake(on, { state: 'busy' })
  mock.clock(on)
  const r = await $.tool.call({ tool: tool('isolated_guide') })
  expect(r.deny).toBeUndefined()
  expect(said(r)).toContain(`A start won’t go now. One already runs`)
  expect(said(r)).toContain('ISOLATED AGENTS: HOW TO USE ONE')
  expect(said(r)).toContain('isolated_start is step 4')
})

test('isolated_start runs the command with the task on stdin and opens the pane', OPTIONS, async ($, on) => {
  const got = engine(on)
  yes(on)
  const calls = installFake(on)
  const clock = mock.clock(on)
  const task = 'Fix the failing tests. Change only src/.'
  const r = await $.tool.call({ tool: tool('isolated_start'), folder: '/tmp/copy', task, minutes: 45, read: ['/tmp/docs'] })
  expect(r.deny).toBeUndefined()
  expect(said(r)).toContain(`Started isolated session ${ID} in /tmp/copy`)
  const run = calls.find((c) => c.argv[2] === 'run')
  expect(run?.argv).toEqual([FAKE, 'isolated', 'run', '--folder', '/tmp/copy', '--read', '/tmp/docs', '--minutes', '45', '--json'])
  expect(run?.stdin).toBe(task)
  expect(run?.argv.join(' ')).not.toContain('Fix the failing')
  await clock.settle()
  expect(got.panes).toEqual(['isolated-session'])
  // It follows the new session at once.
  expect(calls.some((c) => c.argv.join(' ') === `${FAKE} isolated watch ${ID} --json`)).toBe(true)
})

test('isolated_start refused by the server: the server’s words, no pane, no retry', OPTIONS, async ($, on) => {
  const got = engine(on)
  yes(on)
  const calls = installFake(on, { state: 'busy' })
  mock.clock(on)
  const r = await $.tool.call({ tool: tool('isolated_start'), folder: '/tmp/copy', task: 'x' })
  expect(r.isError).toBe(true)
  expect(said(r)).toContain('The isolated session did not start.')
  expect(said(r)).toContain('One isolated session at a time')
  expect(got.panes).toEqual([])
  expect(calls.filter((c) => c.argv[2] === 'run')).toHaveLength(1)
})

test('isolated_start while isolated sessions are off', OPTIONS, async ($, on) => {
  engine(on)
  yes(on)
  installFake(on, { state: 'off' })
  mock.clock(on)
  const r = await $.tool.call({ tool: tool('isolated_start'), folder: '/tmp/copy', task: 'x' })
  expect(r.isError).toBe(true)
  expect(said(r)).toContain('Isolated sessions are off on this server')
})

test('isolated_tell sends the message on stdin; a wrong id is refused', OPTIONS, async ($, on) => {
  engine(on)
  yes(on)
  const calls = installFake(on)
  mock.clock(on)
  const r = await $.tool.call({ tool: tool('isolated_tell'), id: ID, message: '2' })
  expect(said(r)).toBe('Sent.')
  expect(calls.at(-1)?.argv).toEqual([FAKE, 'isolated', 'tell', ID])
  expect(calls.at(-1)?.stdin).toBe('2')
  const bad = await $.tool.call({ tool: tool('isolated_tell'), id: 'nope', message: 'hi' })
  expect(bad.isError).toBe(true)
  expect(said(bad)).toContain('The server refused: fake-cmd: That isn’t a session')
})

test('isolated_stop stops it; a wrong id is refused', OPTIONS, async ($, on) => {
  engine(on)
  yes(on)
  const calls = installFake(on)
  mock.clock(on)
  const r = await $.tool.call({ tool: tool('isolated_stop'), id: ID })
  expect(said(r)).toBe('Stopped. Its container is gone.')
  expect(calls.at(-1)?.argv).toEqual([FAKE, 'isolated', 'stop', ID])
  const bad = await $.tool.call({ tool: tool('isolated_stop'), id: 'nope' })
  expect(bad.isError).toBe(true)
})

test('a missing command: clear words for every tool, and nothing else runs', { options: { command: '/no/such/cmd' } }, async ($, on) => {
  engine(on)
  yes(on)
  const calls = installFake(on)
  mock.clock(on)
  for (const [name, args] of [
    ['isolated_status', {}],
    ['isolated_guide', {}],
    ['isolated_start', { folder: '/tmp/copy', task: 'x' }],
    ['isolated_tell', { id: ID, message: 'hi' }],
    ['isolated_stop', { id: ID }],
  ] as const) {
    const r = await $.tool.call({ tool: tool(name), ...args })
    expect(r.isError).toBe(true)
    expect(said(r)).toContain('The isolated-session command “/no/such/cmd” could not be run')
  }
  // One try per call: no retries.
  expect(calls).toHaveLength(5)
})
