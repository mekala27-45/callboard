import { useCallback } from "react";
import { useSearchParams } from "react-router";

/**
 * Filters live in the address bar, so a view can be shared, reloaded and reached with the
 * back button. A value equal to its default is left out of the address.
 */
export function useParam(name: string, fallback = ""): [string, (next: string) => void] {
  const [params, setParams] = useSearchParams();
  const value = params.get(name) ?? fallback;
  const set = useCallback(
    (next: string) => {
      setParams(
        (current) => {
          const copy = new URLSearchParams(current);
          if (next === "" || next === fallback) copy.delete(name);
          else copy.set(name, next);
          return copy;
        },
        { replace: true },
      );
    },
    [name, fallback, setParams],
  );
  return [value, set];
}

/** Set several filters in one step, so the address changes once. */
export function useSetParams(): (changes: Record<string, string>) => void {
  const [, setParams] = useSearchParams();
  return useCallback(
    (changes) => {
      setParams(
        (current) => {
          const copy = new URLSearchParams(current);
          for (const [name, value] of Object.entries(changes)) {
            if (value === "") copy.delete(name);
            else copy.set(name, value);
          }
          return copy;
        },
        { replace: true },
      );
    },
    [setParams],
  );
}
