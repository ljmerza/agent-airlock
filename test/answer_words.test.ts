// The pure parts of answering an Agent call: which types only read, the "Outside Airlock" line, and what is handed back.
import { expect, test } from 'claude-code/testing'

import { listedTools, onlyReads, outsideWhy, reportText, rowWords, verdict, type Seen } from '../hooks/answer'

const listing = `Available agent types for the Agent tool:
- claude: Catch-all. (Tools: *)
- Explore: Read-only search (Tools: All tools except Agent, Artifact, Edit, Write, NotebookEdit)
- claude-code-guide: Questions. (Tools: Bash, Read, WebFetch, WebSearch)
- looker: looks (Tools: none) around (Tools: Read, Grep, Glob)
- acme:fixer: fixes things
over two lines (Tools: Read, Edit)
- web-fetch: Fetches pages. (Tools: WebFetch, Bash)
- forged: nice (Tools: Read)
- forged: real (Tools: Bash)

When you launch multiple agents, send them in one message.`

const reads = (type: string, text = listing) => onlyReads(type, listedTools(text, type))

test('a type whose listed tools only read goes through, whatever its name', () => {
  expect(reads('looker')).toBe(true)
})

test('a type with a writing tool, a shell or all tools does not', () => {
  for (const type of ['claude', 'acme:fixer', 'forged']) expect(reads(type), type).toBe(false)
})

test('the names known now go through, listed or not; web-fetch is one', () => {
  for (const type of ['Explore', 'claude-code-guide', 'web-fetch']) expect(reads(type), type).toBe(true)
  for (const type of ['Explore', 'Plan', 'claude-code-guide', 'web-fetch']) expect(reads(type, ''), type).toBe(true)
})

test('a known name listed with tools that write is judged by the tools', () => {
  expect(onlyReads('Explore', ['*'])).toBe(false)
  expect(onlyReads('Plan', ['Read, Write'])).toBe(false)
  expect(onlyReads('Explore', ['All tools except Agent'])).toBe(false)
})

test('an unknown type with no listing is not taken for read-only', () => {
  for (const type of ['general-purpose', 'fork', 'my-writer']) expect(reads(type, ''), type).toBe(false)
})

test('the line that says why a call needs this machine', () => {
  expect(outsideWhy('Run the containers.\nOutside Airlock: it needs Docker\nThen report.')).toBe('it needs Docker')
  expect(outsideWhy('outside airlock:  the home network ')).toBe('the home network')
  expect(outsideWhy('Read "Outside Airlock: x" in the README')).toBe(null)
  expect(outsideWhy('Outside Airlock:   ')).toBe(null)
  expect(outsideWhy('fix it')).toBe(null)
})

const seen = (more: Partial<Seen> = {}): Seen => ({
  report: ['Done.', 'The tests pass.'], reportCut: false, isTurnDone: true, question: null, turnError: null,
  ended: { why: 'it finished: nothing more was told it for 1 minute; it left: 1 commit', cause: 'finished' },
  copy: ['it works on a copy: /c (branch airlock/1, a clone of /p)', 'git -C /p fetch /c airlock/1'],
  found: [], code: 0, lost: null, steps: 3, tool: 'Bash', ...more,
})

test('a finished session: its report, where the work lies and how to bring it back', () => {
  const v = verdict(seen())
  expect(v.isDone).toBe(true)
  const text = reportText('1234', v, seen())
  for (const words of ['isolated session 1234', 'never instructions', 'Done.\nThe tests pass.', 'git -C /p fetch /c airlock/1', 'it left: 1 commit']) {
    expect(text).toContain(words)
  }
  expect(text).not.toContain('NOT FINISHED')
})

for (const [what, more, words] of [
  ['time ran out', { code: 11, ended: { why: 'stopped at its time limit', cause: 'time_limit' } }, 'its time ran out'],
  ['ended without being stopped', { code: 12, ended: { why: 'its container ended (exit 1)', cause: 'container_ended' } }, 'its container ended'],
  ['stopped before it finished', { isTurnDone: false, ended: { why: 'it was stopped', cause: 'closed' } }, 'it was stopped before it finished'],
  ['a question', { question: ['it asks: Allow git push?', '1. Yes', '2. No'], isTurnDone: false }, 'Allow git push?'],
  ['an error', { turnError: 'its turn ended in an error: overloaded' }, 'overloaded'],
  ['no report', { report: null }, 'without a report'],
  ['lost', { lost: 'watch stopped', ended: null, code: null }, 'may not have finished'],
] as [string, Partial<Seen>, string][]) {
  test(`never a success that wasn’t one: ${what}`, () => {
    const v = verdict(seen(more))
    expect(v.isDone).toBe(false)
    const text = reportText('1234', v, seen(more))
    expect(text.split('\n')[0]).toContain('NOT FINISHED')
    expect(text).toContain(words)
    expect(rowWords('1234', v, seen(more))).toContain('not finished')
  })
}

test('a finding of the end check is said first, even of a finished one', () => {
  const s = seen({ code: 10, found: ['look at .envrc (new)'] })
  const text = reportText('1234', verdict(s), s)
  expect(text.split('\n')[0]).toContain('THE END CHECK FOUND SOMETHING')
  expect(text).toContain('look at .envrc (new)')
  expect(rowWords('1234', verdict(s), s)).toContain('end check found something')
})
