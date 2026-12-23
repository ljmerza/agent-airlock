import { expect, mock, test } from 'claude-code/testing'

import { engine, MISSING, OPTIONS, run, said } from './engine'
import { COPY, FAKE, ID, installFake } from './fake'

test('session start registers the seven tools and the command', OPTIONS, async ($, on) => {
  const got = engine(on)
  installFake(on)
  mock.clock(on)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  expect([...got.tools].sort()).toEqual(['airlock_guide', 'airlock_more', 'airlock_start', 'airlock_status', 'airlock_stop', 'airlock_tell', 'airlock_watch'])
  expect(got.commands).toEqual(['airlock'])
})

test('airlock_status says what the command says, run as the configured command', OPTIONS, async ($, on) => {
  engine(on)
  const calls = installFake(on)
  mock.clock(on)
  expect(said(await run($, 'airlock_status'))).toContain('Agent Airlock: on')
  expect(calls.at(-1)?.argv).toEqual([FAKE, 'status'])
})

test('airlock_guide hands over the guide, and says to use the tools, never the shell commands', OPTIONS, async ($, on) => {
  engine(on)
  installFake(on, { state: 'busy' })
  mock.clock(on)
  const r = said(await run($, 'airlock_guide'))
  expect(r).toContain(`A start won’t go now. One already runs`)
  expect(r).toContain('AGENT AIRLOCK: HOW TO USE AN ISOLATED SESSION')
  expect(r).toContain('airlock_start')
  expect(r).toContain(`never ${FAKE} run, tell, more or stop in a shell`)
})

test('airlock_start hands over no_internet and clean, each by itself, and says what the command answered', OPTIONS, async ($, on) => {
  engine(on)
  const calls = installFake(on)
  mock.clock(on)
  const flags = async (more: Record<string, unknown>) => {
    const r = await run($, 'airlock_start', { folder: '/tmp/copy', task: 'x', ...more })
    return { argv: calls.filter((c) => c.argv[1] === 'run').at(-1)?.argv.slice(5), words: said(r) }
  }
  const plain = await flags({ no_internet: false, clean: false })
  expect(plain.argv).toEqual(['--json'])
  expect(plain.words).toContain(', internet only, stops at')
  const shut = await flags({ no_internet: true })
  expect(shut.argv).toEqual(['--no-internet', '--json'])
  expect(shut.words).toContain(', no internet, stops at')
  const clean = await flags({ clean: true })
  expect(clean.argv).toEqual(['--clean', '--json'])
  expect(clean.words).toContain(', internet only, clean start, stops at')
  const browser = await flags({ browser: true, no_internet: true })
  expect(browser.argv).toEqual(['--no-internet', '--browser', '--json'])
  expect(browser.words).toContain(', no internet, with a browser, stops at')
  // Only a plain true: a word that isn't one never passes for it.
  expect((await flags({ no_internet: 'yes', clean: 1, browser: 'yes' })).argv).toEqual(['--json'])
})

test('airlock_start hands over sites as one list, and says them', OPTIONS, async ($, on) => {
  engine(on)
  const calls = installFake(on)
  mock.clock(on)
  const r = said(await run($, 'airlock_start', { folder: '/tmp/copy', task: 'x', sites: ['packages', '*.example.com'] }))
  expect(calls.find((c) => c.argv[1] === 'run')?.argv.slice(-3)).toEqual(['--sites', 'packages,*.example.com', '--json'])
  expect(r).toContain(', only packages, *.example.com, stops at')
})

test('airlock_start hands over a preset, and leaves lingering to it', { options: { command: FAKE, lingerMinutes: '25' } }, async ($, on) => {
  engine(on)
  const calls = installFake(on)
  mock.clock(on)
  await run($, 'airlock_start', { folder: '/tmp/copy', task: 'x', preset: 'review', minutes: 5 })
  expect(calls.find((c) => c.argv[1] === 'run')?.argv.slice(5)).toEqual(['--minutes', '5', '--preset', 'review', '--json'])
  for (const preset of ['', 3, ['review'], {}]) {
    expect((await run($, 'airlock_start', { folder: '/tmp/copy', task: 'x', preset })).deny, JSON.stringify(preset)).toContain('one of the owner’s presets')
  }
  expect(calls.filter((c) => c.argv[1] === 'run')).toHaveLength(1)
})

test('sites that can’t be read start nothing, never one with the whole internet', OPTIONS, async ($, on) => {
  engine(on)
  const calls = installFake(on)
  mock.clock(on)
  for (const sites of ['github', [], [''], [1], {}, false]) {
    expect((await run($, 'airlock_start', { folder: '/tmp/copy', task: 'x', sites })).deny, JSON.stringify(sites)).toContain('a list of website names')
  }
  expect(calls).toHaveLength(0)
})

test('airlock_start runs the command with the task on stdin, opens the pane, then follows it', OPTIONS, async ($, on) => {
  const got = engine(on)
  const calls = installFake(on)
  const clock = mock.clock(on)
  const task = 'Fix the failing tests. Change only src/.'
  const r = await run($, 'airlock_start', { folder: '/tmp/copy', task, minutes: 45, read: ['/tmp/docs'] })
  expect(r.deny).toBeUndefined()
  expect(said(r)).toContain(`Started isolated session ${ID} in ${COPY}`)
  expect(said(r)).toContain('The pane shows it live.')
  const started = calls.find((c) => c.argv[1] === 'run')
  expect(started?.argv).toEqual([FAKE, 'run', '--folder', '/tmp/copy', '--read', '/tmp/docs', '--copy', '--minutes', '45', '--json'])
  expect(started?.stdin).toBe(task)
  expect(started?.argv.join(' ')).not.toContain('Fix the failing')
  expect(got.panes).toEqual(['agent-airlock'])
  // Following is work that outlives the call: it starts from the clock, not inside the tool call.
  expect(calls.filter((c) => c.argv[1] === 'watch')).toHaveLength(0)
  await clock.settle()
  expect(calls.filter((c) => c.argv.join(' ') === `${FAKE} watch ${ID} --json`)).toHaveLength(1)
})

test('airlock_start where the pane cannot be shown says so and points to /airlock watch', OPTIONS, async ($, on) => {
  engine(on, { open: 'unplaced' })
  installFake(on)
  mock.clock(on)
  const r = said(await run($, 'airlock_start', { folder: '/tmp/copy', task: 'x' }))
  expect(r).toContain(`Started isolated session ${ID}`)
  expect(r).toContain('The pane isn’t shown now (narrow)')
  expect(r).toContain('/airlock watch')
})

test('airlock_start where the pane is refused still reports the start', OPTIONS, async ($, on) => {
  engine(on, { open: 'refused' })
  installFake(on)
  mock.clock(on)
  const r = await run($, 'airlock_start', { folder: '/tmp/copy', task: 'x' })
  expect(r.deny).toBeUndefined()
  expect(said(r)).toContain(`Started isolated session ${ID}`)
  expect(said(r)).toContain('The pane couldn’t open')
  expect(said(r)).toContain('/airlock watch')
})

test('airlock_start refused by the command: its words, no pane, no retry', OPTIONS, async ($, on) => {
  const got = engine(on)
  const calls = installFake(on, { state: 'busy' })
  mock.clock(on)
  const r = await run($, 'airlock_start', { folder: '/tmp/copy', task: 'x' })
  expect(r.deny).toContain('The isolated session did not start.')
  expect(r.deny).toContain('One isolated session at a time')
  expect(got.panes).toEqual([])
  expect(calls.filter((c) => c.argv[1] === 'run')).toHaveLength(1)
})

test('airlock_start while isolated sessions are off', OPTIONS, async ($, on) => {
  engine(on)
  installFake(on, { state: 'off' })
  mock.clock(on)
  expect((await run($, 'airlock_start', { folder: '/tmp/copy', task: 'x' })).deny).toContain('Agent Airlock is off on this machine')
})

test('Docker being down is not "the command is missing"', OPTIONS, async ($, on) => {
  engine(on)
  installFake(on, { state: 'down' })
  mock.clock(on)
  const r = (await run($, 'airlock_stop', { id: ID })).deny ?? ''
  expect(r).toContain('Docker isn’t answering')
  expect(r).not.toContain('refused')
})

test('airlock_tell sends the message on stdin, waiting long enough for the command’s own retries', OPTIONS, async ($, on) => {
  engine(on)
  const calls = installFake(on)
  mock.clock(on)
  expect(said(await run($, 'airlock_tell', { id: ID, message: '2' }))).toBe('Sent.')
  expect(calls.at(-1)?.argv).toEqual([FAKE, 'tell', ID])
  expect(calls.at(-1)?.stdin).toBe('2')
  expect(calls.at(-1)?.timeoutMs).toBeGreaterThanOrEqual(150_000)
  expect((await run($, 'airlock_tell', { id: 'nope', message: 'hi' })).deny).toContain('That isn’t a session')
})

for (const [name, args] of [
  ['airlock_tell', { id: ID, message: 'hi' }],
  ['airlock_start', { folder: '/tmp/copy', task: 'x' }],
  ['airlock_stop', { id: ID }],
] as const) {
  test(`${name} that times out says it may have gone through, not that the command is missing`, OPTIONS, async ($, on) => {
    engine(on)
    installFake(on, { hang: ['tell', 'run', 'stop'] })
    mock.clock(on)
    const r = (await run($, name, args)).deny ?? ''
    expect(r).toContain('may still have gone through')
    expect(r).toContain('airlock_status')
    expect(r).not.toContain('could not be run')
  })
}

test('airlock_more gives more time and says until when; a wrong id or number is refused', OPTIONS, async ($, on) => {
  engine(on)
  const calls = installFake(on)
  mock.clock(on)
  expect(said(await run($, 'airlock_more', { id: ID, minutes: 40 }))).toMatch(/^It has more time: it stops at \d\d:\d\d at the latest\.$/)
  expect(calls.at(-1)?.argv).toEqual([FAKE, 'more', ID, '40', '--json'])
  await run($, 'airlock_more', { id: ID })
  expect(calls.at(-1)?.argv).toEqual([FAKE, 'more', ID, '--json'])
  expect((await run($, 'airlock_more', { id: 'nope' })).deny).toContain('That isn’t a session')
  const before = calls.length
  for (const minutes of [0, -5, 1.5, '20', null]) expect((await run($, 'airlock_more', { id: ID, minutes })).deny, String(minutes)).toContain('whole number')
  expect(calls).toHaveLength(before)
})

for (const [value, handed] of [['0', ['--linger', '0']], ['25', ['--linger', '25']], ['', []], ['soon', []], ['999', []]] as const) {
  test(`the lingerMinutes option "${value}" is handed over as ${handed.join(' ') || 'nothing'}`, { options: { command: FAKE, lingerMinutes: value } }, async ($, on) => {
    engine(on)
    const calls = installFake(on)
    mock.clock(on)
    await run($, 'airlock_start', { folder: '/tmp/copy', task: 'x' })
    expect(calls.find((c) => c.argv[1] === 'run')?.argv.slice(5)).toEqual([...handed, '--json'])
  })
}

test('airlock_stop stops it; a wrong id is refused', OPTIONS, async ($, on) => {
  engine(on)
  const calls = installFake(on)
  mock.clock(on)
  expect(said(await run($, 'airlock_stop', { id: ID }))).toBe('Stopped. Its container is gone.')
  expect(calls.at(-1)?.argv).toEqual([FAKE, 'stop', ID])
  expect((await run($, 'airlock_stop', { id: 'nope' })).deny).toContain('That isn’t a session')
})

test('a missing command: clear words for every tool, one try each', MISSING, async ($, on) => {
  engine(on)
  const calls = installFake(on)
  mock.clock(on)
  for (const [name, args] of [
    ['airlock_status', {}],
    ['airlock_guide', {}],
    ['airlock_start', { folder: '/tmp/copy', task: 'x' }],
    ['airlock_tell', { id: ID, message: 'hi' }],
    ['airlock_more', { id: ID }],
    ['airlock_stop', { id: ID }],
  ] as const) {
    expect((await run($, name, args)).deny).toContain('The Agent Airlock command “/no/such/cmd” could not be run')
  }
  expect(calls).toHaveLength(6)
})

test('a timeout told only by the time it took (no "timed out" in the error) is still a timeout', OPTIONS, async ($, on) => {
  engine(on)
  const clock = mock.clock(on)
  installFake(on, { hangQuietly: ['tell'], clock })
  const pending = run($, 'airlock_tell', { id: ID, message: 'hi' })
  await clock.advance(150_000)
  const r = (await pending).deny ?? ''
  expect(r).toContain('may still have gone through')
  expect(r).not.toContain('could not be run')
})

test('Esc while a start waits: it stopped waiting, and the session may still be starting', OPTIONS, async ($, on) => {
  engine(on)
  installFake(on, { abort: ['run'] })
  mock.clock(on)
  const r = (await run($, 'airlock_start', { folder: '/tmp/copy', task: 'x' })).deny ?? ''
  expect(r).toContain('stopped waiting')
  expect(r).toContain('may still be starting')
  expect(r).toContain('airlock_status')
  expect(r).not.toContain('could not be run')
})
