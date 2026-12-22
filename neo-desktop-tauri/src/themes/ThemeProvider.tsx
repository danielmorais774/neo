import { useEffect, useLayoutEffect, useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import type { AppTheme } from './themeTypes';
import { ThemeContext } from './themeContext';
import type { ThemeContextValue } from './themeContext';
import { applyThemeRuntime, type ThemeSurface } from './themeRuntime';
import { readStoredTheme, storeTheme, THEME_STORAGE_KEY } from './themeStorage';

export function ThemeProvider({ children, surface = 'main' }: { children: ReactNode; surface?: ThemeSurface }) {
  const [theme, setThemeState] = useState<AppTheme>(() => readStoredTheme());

  useEffect(() => {
    function onStorage(event: StorageEvent) {
      if (event.key === THEME_STORAGE_KEY || event.key === null) setThemeState(readStoredTheme());
    }
    window.addEventListener('storage', onStorage);
    return () => window.removeEventListener('storage', onStorage);
  }, []);

  useLayoutEffect(() => {
    applyThemeRuntime(theme, surface).catch((error) => {
      console.warn('[Neo] Failed to apply native theme runtime:', error);
    });
  }, [theme, surface]);

  const value = useMemo<ThemeContextValue>(
    () => ({
      theme,
      setTheme(newTheme) {
        storeTheme(newTheme);
        setThemeState(newTheme);
      },
    }),
    [theme],
  );

  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>;
}
