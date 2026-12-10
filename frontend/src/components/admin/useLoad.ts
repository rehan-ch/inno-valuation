"use client";

import { useCallback, useEffect, useState } from "react";

import { ApiError } from "@/lib/api/client";

export type Loaded<T> =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | { kind: "ready"; data: T };

export function errorMessage(err: unknown): string {
  return err instanceof ApiError ? err.message : "Something went wrong.";
}

/** Loads ``load()`` now and whenever it changes (pass a memoised function), and can set
 * the data after an action changed it. */
export function useLoad<T>(load: () => Promise<T>) {
  const [state, setState] = useState<Loaded<T>>({ kind: "loading" });

  useEffect(() => {
    let cancelled = false;
    load().then(
      (data) => {
        if (!cancelled) setState({ kind: "ready", data });
      },
      (err: unknown) => {
        if (!cancelled) setState({ kind: "error", message: errorMessage(err) });
      },
    );
    return () => {
      cancelled = true;
    };
  }, [load]);

  const set = useCallback((update: (data: T) => T) => {
    setState((current) =>
      current.kind === "ready" ? { kind: "ready", data: update(current.data) } : current,
    );
  }, []);

  return [state, set] as const;
}
