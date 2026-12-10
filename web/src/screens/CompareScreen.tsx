"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { type ApiFailure, api, type Schemas, toFailure, unwrap } from "@/api/client";
import { Progress, useEvalHeader } from "@/components/EvalShell";
import { Icon } from "@/components/Icon";
import { RefImage } from "@/components/RefImage";
import { ErrorState, InlineError, Loading } from "@/components/States";
import { t } from "@/lib/i18n";

/*
 * S04 비교 (베르니 시안, 2026-12-09): 형태는 비슷하고 특징 하나가 다른 두 이미지를 나란히 두고 고르게 한다.
 * 고르는 것은 이미지 자체를 눌러서 한다(베르니, 2026-12-10). 별도의 '이쪽이 좋아요' 버튼은 두지 않는다.
 * 무엇을 비교하는지(정답 라벨)는 보여 주지 않는다. 둘 다 좋아요, 둘 다 별로예요, 잘 모르겠어요는
 * 방향 정보가 없어 선호 계산에는 쓰지 않고 기록만 한다.
 */
type Choice = "a" | "b" | "both" | "neither" | "unsure";

export function CompareScreen({ sessionId }: { sessionId: string }) {
  const router = useRouter();
  const [session, setSession] = useState<Schemas["SessionOut"] | null>(null);
  const [item, setItem] = useState<Schemas["NextOut"] | null>(null);
  const [fatal, setFatal] = useState<ApiFailure | null>(null);
  const [inline, setInline] = useState<ApiFailure | string | null>(null);
  const [busy, setBusy] = useState(false);
  const [chosen, setChosen] = useState<Choice | null>(null);
  const busyRef = useRef(false);
  const headingRef = useRef<HTMLHeadingElement>(null);

  const load = useCallback(async () => {
    const [s, n] = await Promise.all([
      unwrap(api.GET("/api/v1/sessions/{session_id}", { params: { path: { session_id: sessionId } } })),
      unwrap(api.GET("/api/v1/sessions/{session_id}/next", { params: { path: { session_id: sessionId } } })),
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
      setChosen(choice);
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
        setChosen(null);
      }
    },
    [item, load, sessionId],
  );

  // 머리줄과 진행 줄은 평가 화면과 같게 둔다: 목적, 지금까지 결과 보기, '언제든 그만둘 수 있어요'
  useEvalHeader(
    session ? (
      <>
        <span className="eval-pill eval-pill--static">{t("rate.purpose", { domain: t("rate.domainWeb") })}</span>
        <Link className="eval-pill" href={`/s/${sessionId}/interim`}>
          {t("rate.resultsSoFar")}
        </Link>
      </>
    ) : null,
    session ? "ready" : "loading",
  );

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const el = e.target;
      if (el instanceof HTMLElement && (el.tagName === "INPUT" || el.tagName === "TEXTAREA")) return;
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
        <ErrorState error={fatal} onRetry={() => load().catch((e: unknown) => setFatal(toFailure(e)))} />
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
  const sides = [
    ["a", a, t("compare.altA"), "A"],
    ["b", b, t("compare.altB"), "B"],
  ] as const;
  return (
    <div className="wrap">
      <div className="rate__progress-row">
        <Progress ratings={session.counts.ratings} min={session.finish_min_ratings} />
      </div>
      <section className="compare" aria-busy={busy}>
        <h1 className="compare__question" ref={headingRef} tabIndex={-1}>
          {t("compare.question")}
        </h1>
        <div className="compare__pair">
          {sides.map(([key, img, alt, kbd]) => (
            <div key={`${key}-${img.id}`} className="compare__side">
              <button
                type="button"
                className="compare__frame"
                aria-label={key === "a" ? t("compare.pickA") : t("compare.pickB")}
                aria-keyshortcuts={kbd}
                data-chosen={chosen === key || undefined}
                onClick={() => choose(key)}
                disabled={busy}
              >
                <RefImage
                  as="span"
                  image={img}
                  alt={alt}
                  fit="contain"
                  eager
                  byline={false}
                  sizes="(min-width: 720px) 50vw, 100vw"
                />
              </button>
              {img.source_url ? (
                <div className="compare__row">
                  <a className="compare__src" href={img.source_url} target="_blank" rel="noreferrer">
                    {t("compare.source")}
                    {img.attribution ? <span className="compare__by">{img.attribution}</span> : null}
                    <span className="sr-only">
                      {key === "a" ? t("compare.a") : t("compare.b")} {img.source ?? ""}
                    </span>
                    <Icon name="external" />
                  </a>
                </div>
              ) : img.source ? (
                // 원본 링크가 없는 이미지(AI 생성 이미지 등)도 출처 이름은 보여 준다
                <div className="compare__row">
                  <span className="compare__src">
                    {t("compare.sourceName", { name: img.source })}
                    {img.attribution ? <span className="compare__by">{img.attribution}</span> : null}
                  </span>
                </div>
              ) : null}
            </div>
          ))}
        </div>
        <div className="compare__more">
          <button
            type="button"
            className={`pill ${chosen === "both" ? "pill--solid" : ""}`}
            aria-pressed={chosen === "both"}
            onClick={() => choose("both")}
            disabled={busy}
          >
            {t("compare.both")}
          </button>
          <button
            type="button"
            className={`pill ${chosen === "neither" ? "pill--solid" : ""}`}
            aria-pressed={chosen === "neither"}
            aria-keyshortcuts="N"
            onClick={() => choose("neither")}
            disabled={busy}
          >
            {t("compare.neither")}
          </button>
          <button
            type="button"
            className="pill pill--dashed"
            aria-pressed={chosen === "unsure"}
            onClick={() => choose("unsure")}
            disabled={busy}
          >
            {t("compare.unsure")}
          </button>
        </div>
        <InlineError error={inline} />
      </section>
    </div>
  );
}
