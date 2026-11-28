import type { ReactNode } from "react";

import { ApiError } from "../api/client";

export function Loading({ what }: { what: string }) {
  return (
    <p className="state" role="status">
      Loading {what}.
    </p>
  );
}

/** An error says what happened and what to do next, with the id to quote. */
export function ErrorNote({ error, doing }: { error: unknown; doing: string }) {
  const known = error instanceof ApiError ? error : null;
  return (
    <div className="state state--error" role="alert">
      <p>
        Could not {doing}. {known ? known.message : "Something failed in the page."}
      </p>
      {known?.status === 0 && <p>Check the connection, then reload the page.</p>}
      {known?.requestId && (
        <p className="muted">
          Request id <span className="mono">{known.requestId}</span>
        </p>
      )}
    </div>
  );
}

/** An empty list says so, and says what would fill it. */
export function Empty({ children }: { children: ReactNode }) {
  return <p className="state state--empty">{children}</p>;
}
