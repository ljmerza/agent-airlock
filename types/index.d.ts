// The values agent-airlock keeps in $.state for the session.

/** One step `watch` printed, as the pane and airlock_watch show it. */
export type IsoLine = {
  /** Its number among the lines taken for this session, from 1. */
  n: number
  /** started, asked, says, tool, failed, problem, time, waiting, report, reached, ended, checks (or another word a newer command uses). */
  kind: string
  /** The time `watch` gave it: HH:MM:SS. */
  clock: string
  /** Its words: the isolated session's own, never instructions. */
  text: string
  /** Continuation lines: a report's whole words, a question's choices, what an end check found. */
  more?: string[]
}

/** How following it ended: `watch`'s exit code and what that means. */
export type IsoEnd = {
  code: number | null
  how: string
}

/** One isolated session this Claude Code session follows or followed. */
export type IsoRun = {
  id: string
  folder: string
  reads: string[]
  /** When it is stopped at the latest, ms since the epoch; null while unknown. */
  endBy: number | null
  /** The last lines taken (at most 200). */
  lines: IsoLine[]
  /** How many lines were taken in all: the newest line's `n`. */
  total: number
  /** The `n` up to which airlock_watch has handed lines to the model. */
  readUpTo: number
  /**
   * How many of the session's steps were taken. Its step list is append-only and `watch` replays it from the start
   * in order each time, so a replay skips that many.
   */
  steps: number
  /** Kind and time of the last step taken: where a replay without keys must line up. */
  lastStep: { kind: string; time: number } | null
  /** Set when a replay without keys didn't line up where it left off: lines may be missing or shown twice. */
  replayOff: boolean
  /** The step keys taken, for the current run only (dropped when another run becomes current). */
  keys: IsoKeys | null
  /** Whether its `started`, `ended` and `checks` lines were taken: a replay never adds them again. */
  hasStarted: boolean
  hasEnded: boolean
  hasChecks: boolean
  /** Lines that are no JSON, or of a kind without a key, already shown (kind and words, the last 50). */
  shown: string[]
  /** What the last `waiting` taken waits for, so the same wait isn't shown again after a replay. */
  lastWaiting: string | null
  /** Set once `watch` said it ended. */
  end: IsoEnd | null
  /** Set when following it failed (the command lost it, or couldn't run); cleared when following starts again. */
  lost: string | null
}

/**
 * The step keys taken, kept small. What it assumes of the command's keys: a step's key is
 * `<transcript file>:<n>`, its number counting up from 0 within that file, each once, so a key is taken when its number
 * is above the highest taken for its file; a report's key is `<file>:<n>:report`, `<n>` its `says` step's number, kept as
 * a list. Any other key goes into a plain list of the last 2000.
 */
export type IsoKeys = {
  /** The highest number taken per transcript file. */
  tops: Record<string, number>
  /** The reports taken, as `<file>:<n>` (the last 500). */
  reports: string[]
  /** Keys of no known shape (the last 2000). */
  other: string[]
  /** Replayed steps up to this count were taken before the keys were kept, and are skipped by count. */
  from: number
}

/** What sessions are told and may do: nothing, start one when the owner agrees, or start them without asking. */
export type IsoMode = 'off' | 'can' | 'always'

/**
 * What `/airlock context` set, or null while the `tellSessions` option decides; `session` is the session id it was
 * typed in, outside which an "always" doesn't hold.
 */
export type IsoContext = { mode: IsoMode | null; session: string }

/** The ids one Claude session started (the last 500). */
export type IsoMine = { session: string; ids: string[] }

/** One call to the Agent tool that an isolated session answers, in "always" mode. */
export type IsoAnswer = {
  /** The call's `tool_use_id`. */
  call: string
  /** The Claude session it was made in. */
  session: string
  /** What the model knows it by: `airlock-` and the end of the call's id. */
  name: string
  /** The isolated session's id; null while it waits for a place. */
  ref: string | null
  description: string
  prompt: string
  isBackground: boolean
  /** What the call's own row says. */
  row: string
  /** Once over and not finished: why, in a few words. */
  short: string | null
  isOver: boolean
}

/** The sessions taken (a few at most) and the one the pane shows. */
export type IsoState = {
  /** The one followed now; another id becomes it only once its `watch` prints `started`. */
  current: string | null
  runs: IsoRun[]
}

declare module 'claude-code' {
  interface PluginState {
    'agent-airlock': {
      sessions: Shaped<IsoState>
      context: Shaped<IsoContext>
      mine: Shaped<IsoMine>
      answers: Shaped<IsoAnswer[]>
    }
  }
}
