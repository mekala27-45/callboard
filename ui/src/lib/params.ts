import { useCallback, useEffect } from "react";
import { useSearchParams } from "react-router";

/**
 * The router applies a change of address a moment after it is asked to. A second change
 * made in that moment sees the old address, and building on it would undo the first: press
 * a tab, pick a platform at once, and the tab is gone. So a change builds on the newest
 * address this module has asked for, until the router has caught up with it.
 */
let asked: URLSearchParams | null = null;

type Change = (params: URLSearchParams) => void;

function useChange(): (change: Change) => void {
  const [params, setParams] = useSearchParams();
  useEffect(() => {
    asked = null; // the address the page holds is the newest again
  }, [params]);
  return useCallback(
    (change) => {
      setParams(
        (current) => {
          const next = new URLSearchParams(asked ?? current);
          change(next);
          asked = next;
          return next;
        },
        { replace: true },
      );
    },
    [setParams],
  );
}

/**
 * Filters live in the address bar, so a view can be shared, reloaded and reached with the
 * back button. A value equal to its default is left out of the address.
 */
export function useParam(name: string, fallback = ""): [string, (next: string) => void] {
  const [params] = useSearchParams();
  const change = useChange();
  const value = params.get(name) ?? fallback;
  const set = useCallback(
    (next: string) => {
      change((copy) => {
        if (next === "" || next === fallback) copy.delete(name);
        else copy.set(name, next);
      });
    },
    [name, fallback, change],
  );
  return [value, set];
}

/** Set several filters in one step, so the address changes once. */
export function useSetParams(): (changes: Record<string, string>) => void {
  const change = useChange();
  return useCallback(
    (changes) => {
      change((copy) => {
        for (const [name, value] of Object.entries(changes)) {
          if (value === "") copy.delete(name);
          else copy.set(name, value);
        }
      });
    },
    [change],
  );
}
