"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { type ApiFailure, toFailure } from "@/api/client";

export type Resource<T> =
  | { status: "loading"; data?: undefined; error?: undefined }
  | { status: "ok"; data: T; error?: undefined }
  | { status: "error"; data?: undefined; error: ApiFailure };

/** 화면 하나가 쓰는 데이터 한 덩어리를 불러온다. reload로 다시 부르고, set으로 고친다. */
export function useResource<T>(load: () => Promise<T>, deps: readonly unknown[]) {
  const [state, setState] = useState<Resource<T>>({ status: "loading" });
  const [tick, setTick] = useState(0);
  const loadRef = useRef(load);
  loadRef.current = load;

  useEffect(() => {
    let alive = true;
    setState((s) => (s.status === "ok" ? s : { status: "loading" }));
    loadRef
      .current()
      .then((data) => {
        if (alive) setState({ status: "ok", data });
      })
      .catch((e: unknown) => {
        if (alive) setState({ status: "error", error: toFailure(e) });
      });
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);

  const reload = useCallback(() => setTick((n) => n + 1), []);
  const set = useCallback((data: T) => setState({ status: "ok", data }), []);
  return { ...state, reload, set } as Resource<T> & { reload: () => void; set: (d: T) => void };
}
