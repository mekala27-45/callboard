import { useQuery } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";
import { useNavigate } from "react-router";

import { api } from "../api/client";
import type { SearchHit } from "../api/types";
import { label } from "../lib/format";

function useDebounced(value: string, delay: number): string {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setSettled(value), delay);
    return () => window.clearTimeout(timer);
  }, [value, delay]);
  return settled;
}

function destination(hit: SearchHit): string {
  if (hit.creator_id !== null) return `/creators/${hit.creator_id}`;
  if (hit.detail === "operator") return `/?operator=${hit.id}`;
  if (hit.detail === "account_manager") return `/portfolio?manager=${hit.id}`;
  return "/";
}

/** Search across creators, handles and people, from any page. The slash key jumps to it. */
export function Search() {
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const listId = useId();
  const navigate = useNavigate();
  const query = useDebounced(text.trim(), 200);

  const hits = useQuery({
    queryKey: ["search", query],
    queryFn: () => api.get<SearchHit[]>("/api/search", { q: query }),
    enabled: query.length >= 2,
    staleTime: 30_000,
  });
  const results = query.length >= 2 ? (hits.data ?? []) : [];

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const typing = target !== null && /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName);
      if (event.key === "/" && !typing && !event.metaKey && !event.ctrlKey) {
        event.preventDefault();
        input.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const go = (hit: SearchHit) => {
    setOpen(false);
    setText("");
    input.current?.blur();
    void navigate(destination(hit));
  };

  const showList = open && query.length >= 2;
  return (
    <div className="search" role="search">
      <label className="sr-only" htmlFor={`${listId}-input`}>
        Search creators, handles and people
      </label>
      <input
        ref={input}
        id={`${listId}-input`}
        className="search__input"
        type="search"
        role="combobox"
        autoComplete="off"
        placeholder="Search creators, handles, people"
        aria-expanded={showList}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-activedescendant={
          showList && results[active] ? `${listId}-option-${active}` : undefined
        }
        value={text}
        onChange={(event) => {
          setText(event.target.value);
          setActive(0);
          setOpen(true);
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        onKeyDown={(event) => {
          if (event.key === "ArrowDown") {
            event.preventDefault();
            setActive((index) => Math.min(index + 1, Math.max(results.length - 1, 0)));
          } else if (event.key === "ArrowUp") {
            event.preventDefault();
            setActive((index) => Math.max(index - 1, 0));
          } else if (event.key === "Enter") {
            const hit = results[active];
            if (hit) go(hit);
          } else if (event.key === "Escape") {
            setOpen(false);
            setText("");
          }
        }}
      />
      <kbd className="search__key" aria-hidden="true">
        /
      </kbd>
      <ul
        id={listId}
        className="search__list"
        role="listbox"
        aria-label="Search results"
        hidden={!showList}
      >
        {showList && hits.isPending && <li className="search__note">Searching.</li>}
        {showList && hits.isError && <li className="search__note">Search failed. Try again.</li>}
        {showList && hits.isSuccess && results.length === 0 && (
          <li className="search__note">
            Nothing matches {query}. Try a creator name or part of a handle.
          </li>
        )}
        {results.map((hit, index) => (
          <li
            key={`${hit.kind}-${hit.id}`}
            id={`${listId}-option-${index}`}
            role="option"
            aria-selected={index === active}
            className={`search__hit${index === active ? " search__hit--active" : ""}`}
            // The input loses focus on a press. Choosing on pointer down runs first.
            onPointerDown={(event) => {
              event.preventDefault();
              go(hit);
            }}
            onPointerEnter={() => setActive(index)}
          >
            <span>{hit.label}</span>
            <span className="muted">
              {label(hit.kind)}
              {hit.detail ? `, ${label(hit.detail)}` : ""}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
