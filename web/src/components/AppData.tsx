"use client";

import { createContext, type ReactNode, useCallback, useContext, useEffect, useState } from "react";
import { api, type Schemas, unwrap } from "@/api/client";

type AppData = {
  meta: Schemas["MetaOut"] | null;
  me: Schemas["MeOut"] | null;
  refreshMe: () => Promise<Schemas["MeOut"] | null>;
};

const Ctx = createContext<AppData>({ meta: null, me: null, refreshMe: async () => null });

/** 여러 화면이 함께 쓰는 메타 정보와 계정 상태. */
export function AppDataProvider({ children }: { children: ReactNode }) {
  const [meta, setMeta] = useState<Schemas["MetaOut"] | null>(null);
  const [me, setMe] = useState<Schemas["MeOut"] | null>(null);

  const refreshMe = useCallback(async () => {
    try {
      const m = await unwrap(api.GET("/api/v1/me"));
      setMe(m);
      return m;
    } catch {
      setMe(null);
      return null;
    }
  }, []);

  useEffect(() => {
    unwrap(api.GET("/api/v1/meta"))
      .then(setMeta)
      .catch(() => setMeta(null));
    void refreshMe();
  }, [refreshMe]);

  return <Ctx.Provider value={{ meta, me, refreshMe }}>{children}</Ctx.Provider>;
}

export function useAppData() {
  return useContext(Ctx);
}
