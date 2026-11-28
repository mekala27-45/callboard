import { ApiError } from "../api/client";

/** What the service said is wrong, field by field. Empty when the refusal was about something else. */
export function fieldErrors(error: unknown): Record<string, string> {
  return error instanceof ApiError ? error.fields : {};
}

/**
 * What to say once, above a form. Field errors are shown under their fields, so a refusal
 * that names fields says nothing here.
 */
export function messageOf(error: unknown): string | null {
  if (error === null || error === undefined) return null;
  if (!(error instanceof ApiError)) return "Something failed in the page.";
  return Object.keys(error.fields).length > 0 ? null : error.message;
}
