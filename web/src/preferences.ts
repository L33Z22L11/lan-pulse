import { useSyncExternalStore } from 'react'

export const refreshChoices = [1, 2, 5, 10, 0]
export const themeChoices = { system: '跟随系统', light: '浅色', dark: '深色' } as const
export type Theme = keyof typeof themeChoices
const media = matchMedia('(prefers-color-scheme: dark)')
export function refreshSeconds() {
  const value = Number(localStorage.getItem('lanpulse-refresh') ?? 5)
  return refreshChoices.includes(value) ? value : 5
}
export function theme(): Theme {
  const value = localStorage.getItem('lanpulse-theme')
  return value === 'dark' || value === 'light' ? value : 'system'
}
function applyTheme() {
  const choice = theme()
  const root = document.documentElement
  root.classList.toggle('dark', choice === 'dark' || (choice === 'system' && media.matches))
  const bar = document.querySelector<HTMLMetaElement>('meta[name="theme-color"]')
  if (bar) bar.content = getComputedStyle(root).getPropertyValue('--card').trim()
}
media.addEventListener('change', applyTheme)
window.addEventListener('storage', applyTheme)
applyTheme()
function subscribe(change: () => void) {
  window.addEventListener('lanpulse-preference', change)
  window.addEventListener('storage', change)
  return () => {
    window.removeEventListener('lanpulse-preference', change)
    window.removeEventListener('storage', change)
  }
}
export function setPreference(key: 'theme' | 'refresh', value: string) {
  localStorage.setItem(`lanpulse-${key}`, value)
  applyTheme()
  window.dispatchEvent(new Event('lanpulse-preference'))
}
export function useRefresh() {
  return useSyncExternalStore(subscribe, refreshSeconds)
}
export function useTheme() {
  return useSyncExternalStore(subscribe, theme)
}
