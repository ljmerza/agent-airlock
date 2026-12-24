// Reading what `<cmd> watch <id> --json` prints: one JSON object per line, `{ step, time, ... }`.
// Pure functions, no `$`: the hooks module and the tests both use them.

import type { IsoLine } from '../types'

/** What one printed line comes to. */
export type Taken = {
  /** The line to show; absent for a line that shows nothing (a blank one). */
  line?: Omit<IsoLine, 'n'>
  /**
   * Which kind of line it is for following: `step` is one of the session's steps (asked, says, tool, failed, problem,
   * time, report), which the command lists append-only and replays in order; `other` is a kind this mod doesn't know (shown,
   * never counted as a step); `started`, `waiting`, `reached`, `ended` and `checks` are the command's own lines about the session;
   * `note` is a line that is no JSON.
   */
  role?: 'started' | 'step' | 'other' | 'waiting' | 'reached' | 'ended' | 'checks' | 'note'
  /** The command's own key for a step (or a line of another kind), when the command prints one. */
  key?: string
  /** The time `watch` gave the line, in ms; 0 when it gave none. */
  time?: number
  /** For `waiting`: what it waits for, to tell a new wait from the same one replayed (its time differs each time). */
  waitingKey?: string
  /** For `waiting`: a question that only an answer gets it past. */
  isQuestion?: boolean
  /** For `ended`: the command's own word for why. */
  cause?: string
  /** From a `time` line: when it is stopped at the latest now, after it was given more time. */
  endBy?: number
  /** From `started`: the session's own facts. */
  started?: { id: string; folder: string; reads: string[]; endBy: number | null }
}

const two = (n: number): string => `${n}`.padStart(2, '0')

/** HH:MM:SS of a time in ms, local; `--:--:--` when there is none. */
export function clockOf(time: unknown): string {
  if (typeof time !== 'number' || !Number.isFinite(time)) return '--:--:--'
  const d = new Date(time)
  return `${two(d.getHours())}:${two(d.getMinutes())}:${two(d.getSeconds())}`
}

/** HH:MM of a time in ms, local. */
export function hourMinute(time: number): string {
  const d = new Date(time)
  return `${two(d.getHours())}:${two(d.getMinutes())}`
}

const str = (v: unknown): string => (typeof v === 'string' ? v : '')
const strs = (v: unknown): string[] => (Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string') : [])
/** The kinds of step the command lists; any other kind is shown but not counted. */
const STEP_KINDS = new Set(['asked', 'says', 'tool', 'failed', 'problem', 'time', 'report'])

const isObj = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v)

/** What a session can reach and whether it was a clean start, from what the command said of it. */
export const reachWords = (o: Record<string, unknown>): string => {
  const reach = o.network === 'claude' ? 'no internet' : o.network === 'sites' ? `only ${strs(o.sites).join(', ')}` : 'internet only'
  return `${reach}${o.browser === true ? ', with a browser' : ''}${o.clean === true ? ', clean start' : ''}`
}

/** What `watch` says it waits for, by its `for`. */
const WAITING: Record<string, string> = {
  message: 'its turn is done: tell it something, or stop it',
  answer: 'it has a question that can’t be answered from here',
}

/** Where a session's copy is and how its work comes back, from the command's `copy`; none without one. */
export function copyLines(copy: unknown): string[] {
  if (!isObj(copy) || typeof copy.path !== 'string') return []
  const n = copy.leftBehind
  return [
    `it works on a copy: ${copy.path} (branch ${str(copy.branch)}, a clone of ${str(copy.source)})`,
    ...(typeof n === 'number' && n > 0 ? [`left behind, not in the copy: ${n} uncommitted in the source`] : []),
    'to bring the work back once it has ended (fetch, look, then merge):',
    ...strs(copy.bringBack),
  ]
}

/** `copyLines` as a paragraph after other words. */
export const copyWords = (copy: unknown): string => copyLines(copy).map((l) => `\n${l}`).join('')

/** One line of `watch --json` output. */
export function takeLine(raw: string): Taken {
  const text = raw.replace(/\r$/, '')
  if (text.trim() === '') return {}
  let o: unknown
  try {
    o = JSON.parse(text)
  } catch {
    o = null
  }
  if (!isObj(o) || typeof o.step !== 'string') {
    return { line: { kind: 'note', clock: '--:--:--', text: text.trim() }, role: 'note' }
  }
  const kind = o.step
  const clock = clockOf(o.time)
  const time = typeof o.time === 'number' ? o.time : 0
  const key = typeof o.key === 'string' && o.key !== '' ? { key: o.key } : {}

  switch (kind) {
    case 'started': {
      const id = str(o.ref)
      const folder = str(o.folder)
      const reads = strs(o.reads)
      const endBy = typeof o.endBy === 'number' ? o.endBy : null
      const words = `${id}  ${folder}${reads.length > 0 ? ` (reads ${reads.join(', ')})` : ''}, ${reachWords(o)}${
        endBy !== null ? `, stops at ${hourMinute(endBy)} at the latest` : ''
      }`
      return { line: { kind, clock, text: words }, role: 'started', started: { id, folder, reads, endBy } }
    }
    case 'waiting': {
      const menu = isObj(o.menu) ? o.menu : null
      const waitingFor = str(o.for)
      const waitingKey = `${waitingFor}|${JSON.stringify(menu)}`
      if (menu) {
        const choices = Array.isArray(menu.choices) ? menu.choices : []
        const more = choices.map((c, i) => {
          const one = isObj(c) ? c : {}
          const tick = typeof one.isTicked === 'boolean' ? (one.isTicked ? '[x] ' : '[ ] ') : ''
          const detail = str(one.detail)
          return `${i + 1}. ${tick}${str(one.caption)}${detail ? ` (${detail})` : ''}`
        })
        more.push('answer with airlock_tell and the number of a choice')
        return { line: { kind, clock, text: `it asks: ${str(menu.question)}`, more }, role: 'waiting', waitingKey, isQuestion: true }
      }
      const linger = typeof o.linger === 'number' && o.linger > 0 ? ` (left alone, it ends by itself after ${o.linger} min)` : ''
      return { line: { kind, clock, text: `${WAITING[waitingFor] ?? waitingFor}${linger}` }, role: 'waiting', waitingKey, ...(waitingFor === 'answer' ? { isQuestion: true } : {}) }
    }
    case 'report': {
      const lines = strs(o.lines)
      const content = str(o.content)
      const head = o.isCut === true ? 'what it said last, in its own words (cut):' : 'all of what it said last, in its own words:'
      return {
        line: { kind, clock, text: head, more: lines.length > 0 ? lines : content ? [content] : [] },
        role: 'step',
        time,
        ...key,
      }
    }
    case 'reached':
      // The door's own count of the websites asked for: the command's words, with names the session chose.
      return { line: { kind, clock, text: str(o.content) }, role: 'reached' }
    case 'ended': {
      const more = copyLines(o.copy)
      return { line: { kind, clock, text: str(o.why) || str(o.cause), ...(more.length > 0 ? { more } : {}) }, role: 'ended', cause: str(o.cause) }
    }
    case 'checks': {
      const found = strs(o.found)
      const ran = Array.isArray(o.checks) ? o.checks.length : 0
      return {
        line: { kind, clock, text: found.length > 0 ? `found ${found.length}:` : ran > 0 ? 'nothing found' : 'none ran', ...(found.length > 0 ? { more: found } : {}) },
        role: 'checks',
      }
    }
    default: {
      // asked, says, tool, failed, problem, time, and any kind a newer command adds (shown, not counted).
      const tool = str(o.tool)
      const helper = str(o.helper)
      const content = str(o.content)
      const who = `${helper ? `(helper ${helper}) ` : ''}${tool}`
      const words = tool ? (content ? `${who}: ${content}` : who) : `${who}${content}`
      return { line: { kind, clock, text: words }, role: STEP_KINDS.has(kind) ? 'step' : 'other', time, ...key, ...(kind === 'time' && typeof o.endBy === 'number' ? { endBy: o.endBy } : {}) }
    }
  }
}

/** What `watch`'s exit code says, in words; `isEnded` false when it was only not followed to the end. */
export function exitMeaning(code: number | null, signal: string | null): { isEnded: boolean; how: string } {
  switch (code) {
    case 0:
      return { isEnded: true, how: 'it ended, and the check of its folder found nothing' }
    case 10:
      return { isEnded: true, how: 'it ended, and the end check found something: read the checks lines and tell the owner' }
    case 11:
      return { isEnded: true, how: 'its time was up: the work may be half done' }
    case 12:
      return { isEnded: true, how: 'it ended without being stopped: the ended line says why' }
    default:
      return { isEnded: false, how: signal ? `following it stopped (${signal})` : `following it stopped (exit ${code ?? 'unknown'})` }
  }
}

/** A line as text: `HH:MM:SS kind     words`, its continuation lines behind a bar. */
export function lineText(l: IsoLine): string {
  const head = `${l.clock} ${l.kind.padEnd(8)} ${l.text}`
  return l.more && l.more.length > 0 ? [head, ...l.more.map((m) => `         | ${m}`)].join('\n') : head
}
