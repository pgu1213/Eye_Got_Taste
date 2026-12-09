"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  type ApiFailure,
  api,
  type Schemas,
  toFailure,
  unwrap,
} from "@/api/client";
import { Progress } from "@/components/EvalShell";
import { RefImage } from "@/components/RefImage";
import { ErrorState, InlineError, Loading } from "@/components/States";
import { t } from "@/lib/i18n";

type Choice = "a" | "b" | "neither";

export function CompareScreen({ sessionId }: { sessionId: string }) {
  const router = useRouter();
  const [session, setSession] = useState<Schemas["SessionOut"] | null>(null);
  const [item, setItem] = useState<Schemas["NextOut"] | null>(null);
  const [fatal, setFatal] = useState<ApiFailure | null>(null);
  const [inline, setInline] = useState<ApiFailure | string | null>(null);
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);
  const headingRef = useRef<HTMLHeadingElement>(null);

  const load = useCallback(async () => {
    const [s, n] = await Promise.all([
      unwrap(
        api.GET("/api/v1/sessions/{session_id}", {
          params: { path: { session_id: sessionId } },
        }),
      ),
      unwrap(
        api.GET("/api/v1/sessions/{session_id}/next", {
          params: { path: { session_id: sessionId } },
        }),
      ),
    ]);
    if (n.kind !== "pair" || s.state === "finished") {
      setItem(null);
      router.replace(`/s/${sessionId}/rate`);
      return;
    }
    setSession(s);
    setItem(n);
  }, [router, sessionId]);

  useEffect(() => {
    load().catch((e: unknown) => setFatal(toFailure(e)));
  }, [load]);

  const choose = useCallback(
    async (choice: Choice) => {
      if (busyRef.current || !item?.pair) return;
      busyRef.current = true;
      setBusy(true);
      setInline(null);
      try {
        await unwrap(
          api.POST("/api/v1/sessions/{session_id}/responses", {
            params: { path: { session_id: sessionId } },
            body: { kind: "pair", pair_id: item.pair.id, choice },
          }),
        );
        await load();
        headingRef.current?.focus({ preventScroll: true });
      } catch (e) {
        const f = toFailure(e);
        if (f.code === "stale_item") {
          setInline(t("rate.stale"));
          await load().catch((x: unknown) => setFatal(toFailure(x)));
        } else {
          setInline(f);
        }
      } finally {
        busyRef.current = false;
        setBusy(false);
      }
    },
    [item, load, sessionId],
  );

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const el = e.target;
      if (
        el instanceof HTMLElement &&
        (el.tagName === "INPUT" || el.tagName === "TEXTAREA")
      )
        return;
      const k = e.key.toLowerCase();
      if (k === "a" || k === "b" || k === "n") {
        e.preventDefault();
        void choose(k === "n" ? "neither" : k);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [choose]);

  if (fatal) {
    return (
      <div className="wrap">
        <ErrorState
          error={fatal}
          onRetry={() => load().catch((e: unknown) => setFatal(toFailure(e)))}
        />
      </div>
    );
  }
  if (!session || !item?.pair) {
    return (
      <div className="wrap">
        <h1 className="sr-only">{t("compare.title")}</h1>
        <Loading />
      </div>
    );
  }

  const { a, b } = item.pair;
  return (
    <div className="wrap">
      <div className="rate__progress-row">
        <Progress
          ratings={session.counts.ratings}
          min={session.finish_min_ratings}
          limit={session.rating_limit}
        />
      </div>
      <section className="compare" aria-busy={busy}>
        <h1 className="rate__question" ref={headingRef} tabIndex={-1}>
          {t("compare.question")}
        </h1>
        <div className="compare__pair">
          {(
            [
              ["a", a, t("compare.a"), t("compare.altA"), "A"],
              ["b", b, t("compare.b"), t("compare.altB"), "B"],
            ] as const
          ).map(([key, img, label, alt, kbd]) => (
            <button
              key={`${key}-${img.id}`}
              type="button"
              className="compare__side"
              onClick={() => choose(key)}
              disabled={busy}
            >
              <RefImage
                image={img}
                alt={alt}
                fit="contain"
                eager
                sizes="(min-width: 720px) 50vw, 100vw"
              />
              <span className="compare__label">
                {label}
                <kbd aria-hidden="true">{kbd}</kbd>
              </span>
            </button>
          ))}
        </div>
        <div className="compare__foot">
          <button
            type="button"
            className="btn btn--ghost"
            onClick={() => choose("neither")}
            disabled={busy}
          >
            {t("compare.neither")}
            <kbd aria-hidden="true">N</kbd>
          </button>
          <p className="keys">{t("compare.keys")}</p>
        </div>
        <InlineError error={inline} />
      </section>
    </div>
  );
}
