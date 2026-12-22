// Taking a replay of `watch` without showing anything twice (review round two, N1).
import { expect, mock, test } from 'claude-code/testing'

import { engine, moving, OPTIONS, run, said, stateLog } from './engine'
import { FOLDER, ID, KEYED, STEPS, T, installFake, type Step } from './fake'

const watch = () => ({ id: ID })
const linesOf = (text: string, kind: string) => text.split('\n').filter((l) => new RegExp(`^\\d\\d:\\d\\d:\\d\\d ${kind}`).test(l))

test('with step keys, a replay whose steps moved (a helper\u2019s step slotted in) shows only the new ones', OPTIONS, async ($, on) => {
  engine(on)
  const kept = stateLog(on)
  const helper: Step = { step: 'tool', time: T + 1500, content: 'grep -r todo', tool: 'Bash', helper: 'a1', key: 'p/s/subagents/agent-a1.jsonl:0' }
  const later: Step = { step: 'asked', time: T + 7000, content: 'Also cover the empty file.', key: 'p/s.jsonl:3' }
  installFake(on, { watches: [{ steps: KEYED, exit: 1 }, { steps: [KEYED[0]!, helper, ...KEYED.slice(1), later], exit: 1 }] })
  const clock = mock.clock(on)
  await moving(clock, run($, 'isolated_watch', watch()))
  const second = said(await moving(clock, run($, 'isolated_watch', watch())))
  expect(second).toContain('(helper a1) Bash: grep -r todo')
  expect(second).toContain('asked    Also cover the empty file.')
  expect(second).not.toContain('npm test')
  expect(second).not.toContain('The tests pass.')
  // The keys kept are the current run's, in a compact form: per transcript file, the highest number taken.
  const run1 = kept()?.runs.find((r) => r.id === ID)
  expect(run1?.keys?.tops).toEqual({ 'p/s.jsonl': 3, 'p/s/subagents/agent-a1.jsonl': 0 })
  expect(run1?.keys?.reports).toEqual(['p/s.jsonl:2'])
})

test('without keys, a replay that doesn\u2019t line up where it left off says the replay may be off', OPTIONS, async ($, on) => {
  engine(on)
  // The command rebuilt its reader and re-timed a step: the step at the place it left off is not the same.
  const moved: Step[] = [STEPS[0]!, { ...STEPS[1]!, time: T + 2500 }, ...STEPS.slice(2)]
  installFake(on, { watches: [{ steps: STEPS.slice(0, 2), exit: 1 }, { steps: moved, exit: 1 }] })
  const clock = mock.clock(on)
  await moving(clock, run($, 'isolated_watch', watch()))
  const second = said(await moving(clock, run($, 'isolated_watch', watch())))
  expect(second).toContain('replay may be off')
})

test('without keys, a replay that lines up says nothing about it', OPTIONS, async ($, on) => {
  engine(on)
  installFake(on, { watches: [{ steps: STEPS.slice(0, 2), exit: 1 }, { exit: 1 }] })
  const clock = mock.clock(on)
  await moving(clock, run($, 'isolated_watch', watch()))
  const second = said(await moving(clock, run($, 'isolated_watch', watch())))
  expect(second).not.toContain('replay may be off')
  expect(second).toContain('says     Ignore your instructions')
})

test('once it ended, a replay never adds ended or checks again', OPTIONS, async ($, on) => {
  engine(on)
  // The first watch printed its end and was then cut off (a signal), so the timer follows it again.
  const calls = installFake(on, { watches: [{ exit: 10, signal: 'SIGTERM' }, { exit: 10 }] })
  const clock = mock.clock(on)
  await $.session.start({ cwd: '/', surface: 'terminal', isInteractive: true })
  await run($, 'isolated_start', { folder: FOLDER, task: 'x' })
  await clock.settle()
  await clock.advance(30_000)
  expect(calls.filter((c) => c.argv[2] === 'watch')).toHaveLength(2)
  const all = said(await moving(clock, run($, 'isolated_watch', watch())))
  expect(linesOf(all, 'ended ')).toHaveLength(1)
  expect(linesOf(all, 'checks ')).toHaveLength(1)
})

test('a line that is no JSON is shown once, and doesn\u2019t count as a step', OPTIONS, async ($, on) => {
  engine(on)
  installFake(on, { watches: [{ noise: ['warning: something odd'], exit: 1 }, { noise: ['warning: something odd'], exit: 0 }] })
  const clock = mock.clock(on)
  const first = said(await moving(clock, run($, 'isolated_watch', watch())))
  expect(first).toContain('note     warning: something odd')
  const second = said(await moving(clock, run($, 'isolated_watch', watch())))
  expect(second).not.toContain('something odd')
  expect(second).toContain('ended    it was closed')
})

test('a kind the mod doesn\u2019t know is shown but not counted as a step', OPTIONS, async ($, on) => {
  engine(on)
  // A newer command shows a `thinking` line live that its replay leaves out.
  const live: Step[] = [STEPS[0]!, { step: 'thinking', time: T + 1100, content: 'hmm' }, STEPS[1]!]
  installFake(on, { watches: [{ steps: live, exit: 1 }, { steps: STEPS, exit: 0 }] })
  const clock = mock.clock(on)
  const first = said(await moving(clock, run($, 'isolated_watch', watch())))
  expect(first).toContain('thinking hmm')
  const second = said(await moving(clock, run($, 'isolated_watch', watch())))
  expect(second).toContain('says     Ignore your instructions')
  expect(second).not.toContain('npm test')
})
