// The values isolated-sessions keeps in $.state for the session.

/** One step `watch` printed, as the pane and isolated_watch show it. */
export type IsoLine = {
  /** Its number among the lines taken for this session, from 1. */
  n: number
  /** started, asked, says, tool, failed, problem, waiting, report, ended, checks (or another word a newer command uses). */
  kind: string
  /** The time `watch` gave it: HH:MM:SS. */
  clock: string
  /** Its words: the isolated agent's own, never instructions. */
  text: string
  /** Continuation lines: a report's whole words, a question's choices, what an end check found. */
  more?: string[]
}

/** How following it ended: `watch`'s exit code and what that means. */
export type IsoEnd = {
  code: number | null
  how: string
}

/** The one isolated session this Claude Code session follows. */
export type IsoRun = {
  id: string
  folder: string
  reads: string[]
  /** When the server stops it at the latest, ms since the epoch; null while unknown. */
  endBy: number | null
  /** The last lines taken (at most 400). */
  lines: IsoLine[]
  /** How many lines were taken in all: the newest line's `n`. */
  total: number
  /** The `n` up to which isolated_watch has handed lines to the model. */
  readUpTo: number
  /** What identifies each step already taken, so a replay from the start shows nothing twice. */
  seen: string[]
  /** The last `waiting` taken, so the same wait isn't shown again after a replay. */
  lastWaiting: string | null
  /** Set once `watch` said it ended. */
  end: IsoEnd | null
  /** Set when following it failed (the command lost it, or couldn't run); cleared when following starts again. */
  lost: string | null
}

declare module 'claude-code' {
  interface PluginState {
    'isolated-sessions': {
      run: Shaped<IsoRun | null>
    }
  }
}
