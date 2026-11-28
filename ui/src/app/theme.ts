import { useEffect, useState } from "react";

export type Theme = "system" | "light" | "dark";

const KEY = "callboard:theme";

function stored(): Theme {
  try {
    const value = window.localStorage.getItem(KEY);
    return value === "light" || value === "dark" ? value : "system";
  } catch {
    return "system"; // storage is blocked: follow the system and keep the choice in memory
  }
}

export function applyTheme(theme: Theme): void {
  if (theme === "system") delete document.documentElement.dataset.theme;
  else document.documentElement.dataset.theme = theme;
}

/** The theme follows the system until a person picks one. The choice stays in this browser. */
export function useTheme(): [Theme, (next: Theme) => void] {
  const [theme, setTheme] = useState<Theme>(stored);
  useEffect(() => {
    applyTheme(theme);
    try {
      if (theme === "system") window.localStorage.removeItem(KEY);
      else window.localStorage.setItem(KEY, theme);
    } catch {
      // Nothing to do. The choice still holds until the page is closed.
    }
  }, [theme]);
  return [theme, setTheme];
}

export function applyStoredTheme(): void {
  applyTheme(stored());
}
