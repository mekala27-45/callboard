import type { components } from "./schema";

// The console answers every refusal in one shape. The simulated vendors, which the chaos
// page talks to, name the code "error" as many vendors do.
type ErrorBody = (Partial<components["schemas"]["ErrorBody"]> & { error?: string }) | undefined;

/** What the service says when it refuses. The request id is what a person quotes to support. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly fields: Record<string, string>;
  readonly requestId: string | null;

  constructor(status: number, body: ErrorBody, requestId: string | null) {
    super(body?.message ?? "The service did not answer. Check the connection and try again.");
    this.name = "ApiError";
    this.status = status;
    this.code = body?.code ?? body?.error ?? "unreachable";
    this.fields = body?.fields ?? {};
    this.requestId = body?.request_id ?? requestId;
  }
}

export type Params = Record<string, string | number | boolean | null | undefined>;

function withParams(path: string, params?: Params): string {
  if (!params) return path;
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== null && value !== undefined && value !== "") search.set(key, String(value));
  }
  const query = search.toString();
  return query ? `${path}?${query}` : path;
}

async function send<T>(
  method: string,
  path: string,
  body?: unknown,
  extra: Record<string, string> = {},
): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      method,
      credentials: "same-origin",
      headers: {
        Accept: "application/json",
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
        ...extra,
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, undefined, null);
  }
  const requestId = response.headers.get("X-Request-Id");
  if (response.status === 204) return undefined as T;
  let parsed: unknown;
  try {
    parsed = await response.json();
  } catch {
    parsed = undefined;
  }
  if (!response.ok) throw new ApiError(response.status, parsed as ErrorBody, requestId);
  return parsed as T;
}

export const api = {
  get: <T>(path: string, params?: Params) => send<T>("GET", withParams(path, params)),
  /** `headers` carries an Idempotency-Key where a second press must not create a second row. */
  post: <T>(path: string, body: unknown = {}, headers?: Record<string, string>) =>
    send<T>("POST", path, body, headers),
  delete: <T>(path: string) => send<T>("DELETE", path),
};
