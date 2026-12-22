import type { AppTheme } from './themeTypes';
import { APP_THEMES, DEFAULT_APP_THEME } from './themeTypes';

export const THEME_STORAGE_KEY = 'neo.theme';

export function isAppTheme(value: unknown): value is AppTheme {
  return typeof value === 'string' && APP_THEMES.includes(value as AppTheme);
}

export function readStoredTheme(): AppTheme {
  if (typeof window === 'undefined') return DEFAULT_APP_THEME;

  const stored = window.localStorage.getItem(THEME_STORAGE_KEY);
  // The old provider saved 'default' even without an explicit selection.
  return isAppTheme(stored) ? stored : DEFAULT_APP_THEME;
}

export function storeTheme(theme: AppTheme): void {
  window.localStorage.setItem(THEME_STORAGE_KEY, theme);
}
