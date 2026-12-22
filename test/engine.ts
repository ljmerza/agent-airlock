// What sits beneath the plugin in a session, answered plainly for the tests (nothing sits beneath a plugin there).
import type { On } from 'claude-code'
import type { Engine } from 'claude-code/testing'

export type Got = { tools: string[]; commands: string[]; panes: string[]; toasts: string[]; notes: string[]; invalidates: number }
export type EngineOptions = { open?: 'placed' | 'unplaced' | 'refused'; sessionId?: () => string }

export function engine(on: On, o: EngineOptions = {}): Got {
  const got: Got = { tools: [], commands: [], panes: [], toasts: [], notes: [], invalidates: 0 }
  on('session.start', (_$, e) => ({ cwd: e.cwd }))
  on('tool.register', (_$, e) => {
    got.tools.push(e.name)
    return { value: { tool: `mcp__agent-airlock__${e.name}` } }
  })
  on('command.register', (_$, e) => {
    got.commands.push(e.name)
    return { value: { command: e.name } }
  })
  on('ui.open', (_$, e) => {
    got.panes.push(e.id)
    if (o.open === 'refused') return { deny: 'another plugin holds that pane' }
    if (o.open === 'unplaced') return { value: { isPlaced: false as const, reason: 'narrow' as const } }
    return { value: { isPlaced: true as const } }
  })
  on('ui.toast', (_$, e) => {
    got.toasts.push(String(e.text))
    return { value: undefined }
  })
  on('ui.notify', (_$, e) => {
    got.notes.push(String(e.text))
    return { value: { isSent: true as const, channel: 'terminal_bell' as const } }
  })
  on('ui.invalidate', () => {
    got.invalidates += 1
    return { value: undefined }
  })
  on('process.hookEnv', () => ({ value: {} }))
  on('session.id', () => ({ value: o.sessionId?.() ?? 'session-1' }))
  on('session.cwd', () => ({ value: '/tmp/project/sub' }))
  on('session.root', () => ({ value: '/tmp/project' }))
  return got
}

/** The person says yes to every permission ask (a test can't play a person; a PermissionRequest hook stands in). */
export function yes(on: On): void {
  on('classic.PermissionRequest', () => ({ decision: { behavior: 'allow' as const } }))
}

export const OPTIONS = { options: { command: '/opt/fake/fake-cmd' } }
export const MISSING = { options: { command: '/no/such/cmd' } }
export const tool = (name: string) => `mcp__agent-airlock__${name}` as const

let uses = 0
/** Runs one of the mod's tools as the engine does once a call was allowed (its permission is tested on its own). */
export function run($: Engine, name: string, args: Record<string, unknown> = {}) {
  uses += 1
  return $.tool.run({ tool: tool(name), tool_use_id: `toolu_${uses}`, ...args })
}

/** The text the model reads from a tool call's result, or its error. */
export const said = (r: { text?: string; deny?: string; result?: unknown }): string =>
  r.deny ?? r.text ?? (typeof r.result === 'string' ? r.result : JSON.stringify(r.result))

/** The person typing `/airlock <args>` at the prompt (or the origin given). */
export const typed = (args: string, kind: 'composer' | 'sdk' | 'bridge' = 'composer') => ({
  command: 'airlock',
  args,
  origin: { kind },
  presentation: { isFullscreen: true, columns: 160 },
})

/** Calls the tool while the mocked clock moves on, so its short waits end; resolves its result. */
export async function moving<T>(clock: { advance: (ms: number) => Promise<void> }, call: Promise<T>): Promise<T> {
  await clock.advance(5000)
  return call
}

/** The state the plugin last wrote, passing each write on to the kit. */
export function stateLog(on: On): () => import('../types').IsoState | undefined {
  let last: unknown
  on('state.set', (_$, e, next) => {
    last = e.value
    return next(e)
  })
  return () => (last as { value: import('../types').IsoState } | undefined)?.value
}
