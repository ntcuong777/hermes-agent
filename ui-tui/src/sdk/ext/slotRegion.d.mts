export const ALGO: string
export function normalize(text: string): string
export function statements(source: string): { head: string; text: string }[]
export function regionText(source: string, symbols: readonly string[]): string
export function regionHash(source: string, symbols?: readonly string[]): string
