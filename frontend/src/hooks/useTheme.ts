import { useCallback, useEffect, useState } from "react";

export type ThemeChoice = "light" | "dark" | "system";

const storageKey = "knowledgehub.theme";
const darkQuery = "(prefers-color-scheme: dark)";

function readChoice(): ThemeChoice {
  const saved = window.localStorage.getItem(storageKey);
  return saved === "dark" || saved === "system" ? saved : "light";
}

function systemIsDark(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia(darkQuery).matches;
}

function apply(choice: ThemeChoice) {
  const dark = choice === "dark" || (choice === "system" && systemIsDark());
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", dark ? "#0d1220" : "#ffffff");
}

/**
 * White is the default look. Dark is there for those who pick it, either
 * directly or by following the device setting.
 */
export function useTheme() {
  const [choice, setChoice] = useState<ThemeChoice>(readChoice);

  useEffect(() => {
    apply(choice);
    window.localStorage.setItem(storageKey, choice);

    if (choice !== "system" || typeof window.matchMedia !== "function") return;

    const media = window.matchMedia(darkQuery);
    const onChange = () => apply("system");
    media.addEventListener("change", onChange);
    return () => media.removeEventListener("change", onChange);
  }, [choice]);

  const set = useCallback((next: ThemeChoice) => setChoice(next), []);
  return { theme: choice, setTheme: set };
}
