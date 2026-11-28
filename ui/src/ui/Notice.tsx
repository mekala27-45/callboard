import { createContext, useCallback, useContext, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";

interface NoticeValue {
  /** Say what an action did. Read out to screen readers and shown for a few seconds. */
  say: (message: string, failed?: boolean) => void;
}

const NoticeContext = createContext<NoticeValue>({ say: () => undefined });

export function useNotice(): NoticeValue {
  return useContext(NoticeContext);
}

export function NoticeProvider({ children }: { children: ReactNode }) {
  const [notice, setNotice] = useState<{ message: string; failed: boolean } | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const say = useCallback((message: string, failed = false) => {
    window.clearTimeout(timer.current);
    setNotice({ message, failed });
    timer.current = window.setTimeout(() => setNotice(null), 8000);
  }, []);
  const value = useMemo(() => ({ say }), [say]);
  return (
    <NoticeContext.Provider value={value}>
      {children}
      <div className="notice-region" role="status" aria-live="polite">
        {notice && (
          <p className={`notice${notice.failed ? " notice--failed" : ""}`}>{notice.message}</p>
        )}
      </div>
    </NoticeContext.Provider>
  );
}
