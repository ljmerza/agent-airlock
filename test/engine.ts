// What sits beneath the plugin in a session, answered plainly for the tests (nothing sits beneath a plugin there).
import type { On } from 'claude-code'

export type Got = { tools: string[]; commands: string[]; panes: string[]; toasts: string[] }

export function engine(on: On): Got {
  const got: Got = { tools: [], commands: [], panes: [], toasts: [] }
  on('session.start', (_$, e) => ({ cwd: e.cwd }))
  on('tool.register', (_$, e) => {
    got.tools.push(e.name)
    return { value: { tool: `mcp__isolated-sessions__${e.name}` } }
  })
  on('command.register', (_$, e) => {
    got.commands.push(e.name)
    return { value: { command: e.name } }
  })
  on('ui.open', (_$, e) => {
    got.panes.push(e.id)
    return { value: { isPlaced: true as const } }
  })
  on('ui.toast', (_$, e) => {
    got.toasts.push(String(e.text))
    return { value: undefined }
  })
  on('ui.invalidate', () => ({ value: undefined }))
  on('process.hookEnv', () => ({ value: {} }))
  return got
}

/** The person says yes to every permission ask (a test can't play a person; a PermissionRequest hook stands in). */
export function yes(on: On): void {
  on('classic.PermissionRequest', () => ({ decision: { behavior: 'allow' as const } }))
}

export const OPTIONS = { options: { command: '/opt/fake/fake-cmd' } }
export const tool = (name: string) => `mcp__isolated-sessions__${name}` as const
/** The text the model reads from a tool call's result, or its error. */
export const said = (r: { text?: string; deny?: string; result?: unknown }): string =>
  r.deny ?? r.text ?? (typeof r.result === 'string' ? r.result : JSON.stringify(r.result))

/** The person typing `/isolated <args>` at the prompt. */
export const typed = (args: string) => ({
  command: 'isolated',
  args,
  origin: { kind: 'composer' as const },
  presentation: { isFullscreen: true, columns: 160 },
})

/** Calls the tool while the mocked clock moves on, so its short waits end; resolves its result. */
export async function moving<T>(clock: { advance: (ms: number) => Promise<void> }, call: Promise<T>): Promise<T> {
  await clock.advance(5000)
  return call
}
