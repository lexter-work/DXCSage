import { quoted, type Command } from './commands'

export interface Starter { title: string; text: string }

const STARTERS: [command: string, title: string, text: (system: string) => string][] = [
  ['sap_sum_status', 'Check upgrade (SUM) status', s => `/sap_sum_status system_name=${quoted(s)}`],
  ['sap_addon_uninstall_guide', 'Find uninstallable add-ons', s => `Which add-ons can be uninstalled on ${s}?`],
  ['sap_user_sod_check', 'Check a user for SoD conflicts', s => `/sap_user_sod_check system_name=${quoted(s)} username=`],
  ['sap_readiness_check', 'Run a readiness check', s => `/sap_readiness_check system_name=${quoted(s)}`],
]

/** What a new chat offers: only commands this user can run, each on the first system it is enabled on. */
export function starters(commands: Command[]): Starter[] {
  return STARTERS.flatMap(([name, title, text]) => {
    const system = commands.find(c => c.name === name)?.systems?.[0]
    return system ? [{ title, text: text(system) }] : []
  })
}
