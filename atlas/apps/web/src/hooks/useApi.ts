import { useCallback, useEffect, useState } from "react";

import { ApiError, apiGet, withQuery } from "../api/client";
import type { QueryValue } from "../api/client";

export interface ApiState<T> {
  data: T | null;
  error: ApiError | null;
  loading: boolean;
  reload: () => void;
}

interface Result<T> {
  path: string | null;
  data: T | null;
  error: ApiError | null;
}

/**
 * Load `route` with `params` and cancel it when either changes or the component
 * unmounts. Pass null to load nothing. During a reload of the
 * same path the previous data stays; data of another path is never returned.
 */
export function useApi<T>(route: string | null, params?: Record<string, QueryValue>): ApiState<T> {
  const path = route === null ? null : withQuery(route, params);
  const [result, setResult] = useState<Result<T>>({ path: null, data: null, error: null });
  const [loading, setLoading] = useState(path !== null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    if (path === null) {
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    apiGet<T>(path, undefined, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) setResult({ path, data, error: null });
      })
      .catch((cause: unknown) => {
        if (controller.signal.aborted) return;
        const error = cause instanceof ApiError ? cause : new ApiError(0, "The response could not be read.");
        setResult({ path, data: null, error });
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [path, version]);

  const reload = useCallback(() => setVersion((current) => current + 1), []);
  const current = path !== null && result.path === path;
  return {
    data: current ? result.data : null,
    error: current ? result.error : null,
    loading: loading || (path !== null && !current),
    reload,
  };
}

/** The last answer, also while the next one loads. For lists that must not vanish during a search. */
export function useKept<T>(value: T | null): T | null {
  const [kept, setKept] = useState(value);
  if (value !== null && value !== kept) setKept(value);
  return value ?? kept;
}

const LATEST = 20;
const MOST = 200; // the API returns no more

/** The newest entries of a list. `showOlder` is null when there is nothing older to load. */
export function useLatest<T>(route: string): ApiState<T[]> & { showOlder: (() => void) | null } {
  const [limit, setLimit] = useState(LATEST);
  const api = useApi<T[]>(route, { limit });
  const data = useKept(api.data);
  return { ...api, data, showOlder: limit === LATEST && data?.length === LATEST ? () => setLimit(MOST) : null };
}
