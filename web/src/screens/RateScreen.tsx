"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { type ApiFailure, api, type Schemas, toFailure, unwrap } from "@/api/client";
import { Progress, useEvalHeader } from "@/components/EvalShell";
import { Icon } from "@/components/Icon";
import { RefImage } from "@/components/RefImage";
import { EmptyState, ErrorState, InlineError, Loading } from "@/components/States";
import { useToast } from "@/components/Toast";
import { type MsgKey, t } from "@/lib/i18n";

type Session = Schemas["SessionOut"];
type Next = Schemas["NextOut"];
type Chip = Schemas["ChipOut"];
type Resp = Schemas["ResponseOut"];

const SCALE = [-2, -1, 0, 1, 2] as const;
const FLAG_REASONS = ["flagInappropriate", "flagBroken", "flagRights", "flagOther"] as const;

const chipKey = (c: { attribute: string; pole: string }) => `${c.attribute}|${c.pole}`;

function isTyping(el: EventTarget | null): boolean {
  if (!(el instanceof HTMLElement)) return false;
  const tag = el.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || el.isContentEditable;
}

/*
 * S03 평가 (베르니 시안, 2026-12-09): 큰 이미지 한 장, 그 아래 5단계와 건너뛰기를 한 줄로,
 * 이미지마다 다른 이유 칩, 아래에 이전 이미지 고치기와 다음. 흰색과 회색만 쓴다.
 * 첫 평가 전에는 몇 장, 몇 분이면 첫 결과가 나오는지 따로 알린다 (시작 버튼 안에서 뺀 안내).
 */
export function RateScreen({ sessionId }: { sessionId: string }) {
  const router = useRouter();
  const toast = useToast();
  const [session, setSession] = useState<Session | null>(null);
  const [item, setItem] = useState<Next | null>(null);
  const [fatal, setFatal] = useState<ApiFailure | null>(null);
  const [inline, setInline] = useState<ApiFailure | string | null>(null);
  const [busy, setBusy] = useState(false);
  const [rating, setRating] = useState<number | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [freeText, setFreeText] = useState("");
  const [imgState, setImgState] = useState<"loading" | "loaded" | "error">("loading");
  const [flagOpen, setFlagOpen] = useState(false);
  const [flagReason, setFlagReason] = useState<(typeof FLAG_REASONS)[number]>("flagInappropriate");
  const [edit, setEdit] = useState<{ list: Resp[]; index: number } | null>(null);
  const [finishing, setFinishing] = useState(false);
  const [writing, setWriting] = useState(false);
  const [intro, setIntro] = useState(false);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const introRef = useRef<HTMLButtonElement>(null);

  const resetAnswer = useCallback(() => {
    setRating(null);
    setPicked(new Set());
    setFreeText("");
    setWriting(false);
    setFlagOpen(false);
    setInline(null);
  }, []);

  const loadCurrent = useCallback(async () => {
    const [s, n] = await Promise.all([
      unwrap(api.GET("/api/v1/sessions/{session_id}", { params: { path: { session_id: sessionId } } })),
      unwrap(api.GET("/api/v1/sessions/{session_id}/next", { params: { path: { session_id: sessionId } } })),
    ]);
    if (s.state !== "finished" && n.kind === "pair") {
      setItem(null);
      router.replace(`/s/${sessionId}/compare`);
      return;
    }
    setSession(s);
    setItem(n);
    // 첫 평가 전 안내: 이 세션에서 한 번만
    if (s.counts.ratings === 0 && s.counts.skips === 0 && !sessionStorage.getItem(`egt-intro-${sessionId}`)) {
      setIntro(true);
    }
  }, [router, sessionId]);

  useEffect(() => {
    loadCurrent().catch((e: unknown) => setFatal(toFailure(e)));
  }, [loadCurrent]);

  const current: Resp | null = edit ? (edit.list[edit.index] ?? null) : null;
  const image = current ? current.image : item?.kind === "reference" ? item.reference : null;
  const chips: Chip[] = (current ? current.chips : item?.kind === "reference" ? item.chips : []) ?? [];

  const handleFailure = useCallback(
    async (e: unknown) => {
      const f = toFailure(e);
      if (f.code === "stale_item") {
        resetAnswer();
        setInline(t("rate.stale"));
        await loadCurrent().catch((x: unknown) => setFatal(toFailure(x)));
        return;
      }
      if (f.code === "session_finished" || f.code === "release_changed") {
        setFatal(f);
        return;
      }
      setInline(f);
    },
    [loadCurrent, resetAnswer],
  );

  const afterAnswer = useCallback(async () => {
    resetAnswer();
    await loadCurrent();
    headingRef.current?.focus({ preventScroll: true });
  }, [loadCurrent, resetAnswer]);

  const reasonsBody = useCallback(
    () => chips.filter((c) => picked.has(chipKey(c))).map((c) => ({ attribute: c.attribute, pole: c.pole })),
    [chips, picked],
  );

  const submit = useCallback(async () => {
    if (busy || rating === null) return;
    setBusy(true);
    setInline(null);
    try {
      if (current) {
        await unwrap(
          api.PUT("/api/v1/sessions/{session_id}/responses/{response_id}", {
            params: { path: { session_id: sessionId, response_id: current.id } },
            body: { rating, reasons: reasonsBody(), free_text: freeText.trim() || null },
          }),
        );
        setEdit(null);
        await afterAnswer();
      } else if (item?.kind === "reference" && item.reference) {
        await unwrap(
          api.POST("/api/v1/sessions/{session_id}/responses", {
            params: { path: { session_id: sessionId } },
            body: {
              kind: "rating",
              reference_id: item.reference.id,
              rating,
              reasons: reasonsBody(),
              free_text: freeText.trim() || null,
            },
          }),
        );
        await afterAnswer();
      }
    } catch (e) {
      await handleFailure(e);
    } finally {
      setBusy(false);
    }
  }, [afterAnswer, busy, current, freeText, handleFailure, item, rating, reasonsBody, sessionId]);

  const skip = useCallback(async () => {
    if (busy || edit || item?.kind !== "reference" || !item.reference) return;
    setBusy(true);
    setInline(null);
    try {
      await unwrap(
        api.POST("/api/v1/sessions/{session_id}/responses", {
          params: { path: { session_id: sessionId } },
          body: { kind: "skip", reference_id: item.reference.id },
        }),
      );
      await afterAnswer();
    } catch (e) {
      await handleFailure(e);
    } finally {
      setBusy(false);
    }
  }, [afterAnswer, busy, edit, handleFailure, item, sessionId]);

  const openEdit = useCallback(async () => {
    if (busy) return;
    setInline(null);
    try {
      const list = edit?.list
        ? edit.list
        : (
            await unwrap(
              api.GET("/api/v1/sessions/{session_id}/history", {
                params: { path: { session_id: sessionId }, query: { limit: 20 } },
              }),
            )
          ).items;
      const nextIndex = edit ? edit.index + 1 : 0;
      const target = list[nextIndex];
      if (!target) {
        setInline(t("rate.noHistory"));
        return;
      }
      if (target.kind === "pair") {
        setInline(t("rate.pairHistory"));
        return;
      }
      setEdit({ list, index: nextIndex });
      setRating(target.rating ?? null);
      setPicked(new Set(target.reasons.map(chipKey)));
      setFreeText(target.free_text ?? "");
      setFlagOpen(false);
    } catch (e) {
      setInline(toFailure(e));
    }
  }, [busy, edit, sessionId]);

  const cancelEdit = useCallback(() => {
    setEdit(null);
    resetAnswer();
  }, [resetAnswer]);

  const sendFlag = useCallback(async () => {
    if (!image || busy) return;
    setBusy(true);
    try {
      await unwrap(
        api.POST("/api/v1/references/{reference_id}/flag", {
          params: { path: { reference_id: image.id } },
          body: { reason: t(`rate.${flagReason}`) },
        }),
      );
      setFlagOpen(false);
      toast(t("rate.flagDone"));
    } catch (e) {
      setInline(toFailure(e));
      setBusy(false);
      return;
    }
    setBusy(false);
    if (!edit) await skip();
  }, [busy, edit, flagReason, image, skip, toast]);

  const finish = useCallback(async () => {
    setFinishing(true);
    try {
      const out = await unwrap(
        api.POST("/api/v1/sessions/{session_id}/finish", { params: { path: { session_id: sessionId } } }),
      );
      router.push(out.profile_version_id ? `/p/${out.profile_version_id}` : "/me");
    } catch (e) {
      setFinishing(false);
      setInline(toFailure(e));
    }
  }, [router, sessionId]);

  const closeIntro = useCallback(() => {
    sessionStorage.setItem(`egt-intro-${sessionId}`, "1");
    setIntro(false);
  }, [sessionId]);

  useEffect(() => {
    if (intro) introRef.current?.focus({ preventScroll: true });
  }, [intro]);

  const pick = useCallback(
    (v: number) => {
      if (intro) closeIntro();
      setRating(v);
    },
    [closeIntro, intro],
  );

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

  // 키보드: 1~5 평가, Enter 다음, S 건너뛰기, ← 이전 답, Esc 닫기
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === "Escape") {
        if (intro) closeIntro();
        else if (flagOpen) setFlagOpen(false);
        else if (edit) cancelEdit();
        return;
      }
      if (isTyping(e.target) || flagOpen) return;
      const target = e.target instanceof HTMLElement ? e.target : null;
      if (/^[1-5]$/.test(e.key)) {
        e.preventDefault();
        pick(Number(e.key) - 3);
        return;
      }
      if (e.key === "Enter") {
        const onOtherControl = target && target.closest("button, a, summary") && !target.closest(".scale__btn");
        if (onOtherControl) return;
        e.preventDefault();
        void submit();
        return;
      }
      if (e.key === "s" || e.key === "S") {
        e.preventDefault();
        void skip();
        return;
      }
      if (e.key === "ArrowLeft") {
        e.preventDefault();
        void openEdit();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [cancelEdit, closeIntro, edit, flagOpen, intro, openEdit, pick, skip, submit]);

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    void submit();
  };

  const guidance = session?.guidance;
  const ratingLabel = useMemo(() => (rating === null ? null : t(`rate.s${rating}` as MsgKey)), [rating]);

  if (fatal) {
    if (fatal.code === "session_finished") {
      return (
        <div className="wrap">
          <EmptyState as="h1" title={t("rate.sessionFinished")}>
            <Link className="btn" href={session?.finished_version_id ? `/p/${session.finished_version_id}` : "/me"}>
              {t("rate.toCollection")}
            </Link>
          </EmptyState>
        </div>
      );
    }
    if (fatal.code === "release_changed") {
      return (
        <div className="wrap">
          <EmptyState as="h1" title={t("rate.releaseChanged")}>
            <Link className="btn" href="/start">
              {t("rate.restart")}
            </Link>
          </EmptyState>
        </div>
      );
    }
    return (
      <div className="wrap">
        <ErrorState
          error={fatal}
          onRetry={() => {
            setFatal(null);
            loadCurrent().catch((e: unknown) => setFatal(toFailure(e)));
          }}
        />
      </div>
    );
  }

  if (!session || !item) {
    return (
      <div className="wrap">
        <h1 className="sr-only">{t("rate.title")}</h1>
        <Loading />
      </div>
    );
  }

  if (session.state === "finished") {
    return (
      <div className="wrap">
        <EmptyState as="h1" title={t("rate.sessionFinished")}>
          <Link className="btn" href={session.finished_version_id ? `/p/${session.finished_version_id}` : "/me"}>
            {t("rate.toCollection")}
          </Link>
        </EmptyState>
      </div>
    );
  }

  const progress = <Progress ratings={session.counts.ratings} min={session.finish_min_ratings} />;

  const endActions = (
    <div className="actions">
      {guidance?.finish_available ? (
        <button type="button" className="btn" onClick={finish} disabled={finishing}>
          {finishing ? t("rate.finishing") : t("rate.finishGo")}
        </button>
      ) : null}
      {guidance?.interim_available ? (
        <Link className="btn btn--ghost" href={`/s/${sessionId}/interim`}>
          {t("rate.interimGo")}
        </Link>
      ) : null}
    </div>
  );

  if (!edit && item.kind === "done") {
    const limit = guidance?.limit_reached;
    return (
      <div className="wrap rate-done">
        <div className="rate__progress-row">{progress}</div>
        <EmptyState
          as="h1"
          title={limit ? t("rate.limitTitle") : t("rate.exhaustedTitle")}
          body={limit ? t("rate.limitBody") : t("rate.exhaustedBody")}
        />
        {endActions}
        <InlineError error={inline} />
      </div>
    );
  }

  const sourceName = image ? (image.source ?? image.id) : "";
  const reasonsTitle =
    rating === null || rating === 0
      ? t("rate.reasonsAny")
      : rating > 0
        ? t("rate.reasonsLike")
        : t("rate.reasonsDislike");

  return (
    <div className="wrap">
      <div className="rate__progress-row">{progress}</div>
      <form className="rate" onSubmit={onSubmit} aria-busy={busy}>
        <h1 className="rate__question sr-only" ref={headingRef} tabIndex={-1}>
          {t("rate.question")}
        </h1>
        {edit ? (
          <div className="eval-note" role="status">
            <strong>{t("rate.editing")}</strong>
            <span>{current?.kind === "skip" ? t("rate.editSkipped") : t("rate.editingBody")}</span>
          </div>
        ) : null}

        <div className="rate__frame" data-ref-id={image?.id}>
          {image ? (
            <RefImage
              key={image.id}
              image={image}
              alt={t("rate.imageAlt")}
              fit="contain"
              eager
              sizes="(min-width: 1200px) 1100px, 100vw"
              showMessages
              byline={false}
              onState={setImgState}
            />
          ) : null}
          {/* 첫 안내가 떠 있는 동안에는 가려지는 출처와 신고 버튼을 두지 않는다 */}
          {image && !intro ? (
            image.source_url ? (
              <a className="rate__credit" href={image.source_url} target="_blank" rel="noreferrer">
                {t("rate.source", { name: sourceName })}
                {image.attribution ? <span className="rate__by"> · {image.attribution}</span> : null}
                <Icon name="external" />
              </a>
            ) : (
              <span className="rate__credit">
                {t("rate.source", { name: sourceName })}
                {image.attribution ? <span className="rate__by"> · {image.attribution}</span> : null}
              </span>
            )
          ) : null}
          {intro ? null : (
            <button
              type="button"
              className="rate__flag"
              aria-expanded={flagOpen}
              aria-controls="flag-form"
              onClick={() => setFlagOpen((v) => !v)}
            >
              <Icon name="flag" />
              {t("rate.flag")}
            </button>
          )}
          {intro ? (
            <section className="rate-intro" aria-labelledby="rate-intro-title">
              <h2 id="rate-intro-title">{t("rate.introTitle")}</h2>
              <p>{t("rate.introBody")}</p>
              <button type="button" className="btn" ref={introRef} onClick={closeIntro}>
                {t("rate.introGo")}
                <Icon name="arrowRight" />
              </button>
            </section>
          ) : null}
        </div>

        {flagOpen ? (
          <div className="flag-form" id="flag-form">
            <fieldset>
              <legend>{t("rate.flagLegend")}</legend>
              {FLAG_REASONS.map((r) => (
                <label key={r}>
                  <input
                    type="radio"
                    name="flag"
                    value={r}
                    checked={flagReason === r}
                    onChange={() => setFlagReason(r)}
                  />
                  {t(`rate.${r}`)}
                </label>
              ))}
            </fieldset>
            <div className="actions">
              <button type="button" className="btn btn--sm" onClick={sendFlag} disabled={busy}>
                {t("rate.flagSend")}
              </button>
              <button type="button" className="btn btn--ghost btn--sm" onClick={() => setFlagOpen(false)}>
                {t("rate.flagCancel")}
              </button>
            </div>
          </div>
        ) : null}

        <fieldset className="scale">
          <legend className="sr-only">{t("rate.scaleLegend")}</legend>
          <div className="scale__row">
            {SCALE.map((v, i) => (
              <button
                key={v}
                type="button"
                className="scale__btn"
                aria-pressed={rating === v}
                aria-keyshortcuts={String(i + 1)}
                onClick={() => pick(v)}
                disabled={imgState === "error" && !edit}
              >
                {t(`rate.s${v}` as MsgKey)}
              </button>
            ))}
            {edit ? null : (
              <button
                type="button"
                className="scale__btn scale__skip"
                aria-keyshortcuts="S"
                onClick={skip}
                disabled={busy}
              >
                {t("rate.skip")}
              </button>
            )}
          </div>
        </fieldset>

        <fieldset className="reasons">
          <legend>
            {reasonsTitle}
            <span>{t("rate.reasonsOptional")}</span>
          </legend>
          <ul className="chips">
            {chips.map((c) => {
              const k = chipKey(c);
              const on = picked.has(k);
              return (
                <li key={k}>
                  <button
                    type="button"
                    className="chip"
                    aria-pressed={on}
                    onClick={() =>
                      setPicked((prev) => {
                        const n = new Set(prev);
                        if (n.has(k)) n.delete(k);
                        else n.add(k);
                        return n;
                      })
                    }
                  >
                    {on ? <Icon name="check" /> : null}
                    {c.text.ko}
                  </button>
                </li>
              );
            })}
            <li>
              <button
                type="button"
                className="chip chip--write"
                aria-expanded={writing || !!freeText}
                aria-controls="free-text-field"
                onClick={() => setWriting((w) => !w)}
              >
                <Icon name="plus" />
                {t("rate.freeText")}
              </button>
            </li>
          </ul>
          {writing || freeText ? (
            <div className="field" id="free-text-field">
              <label htmlFor="free-text" className="sr-only">
                {t("rate.freeText")}
              </label>
              <input
                id="free-text"
                className="input"
                type="text"
                maxLength={2000}
                value={freeText}
                placeholder={t("rate.freeTextPlaceholder")}
                onChange={(e) => setFreeText(e.target.value)}
                autoFocus={writing && !freeText}
              />
            </div>
          ) : null}
        </fieldset>

        {!edit && guidance?.finish_recommended ? (
          <div className="eval-note">
            <span>{t("rate.finishHint")}</span>
            {endActions}
          </div>
        ) : !edit && guidance?.interim_recommended ? (
          <div className="eval-note">
            <span>{t("rate.interimHint")}</span>
            {endActions}
          </div>
        ) : null}

        <div className="rate__nav">
          <div className="rate__nav-back">
            <button type="button" className="pill" onClick={openEdit} disabled={busy} aria-keyshortcuts="ArrowLeft">
              <Icon name="arrowLeft" />
              {edit ? t("rate.backMore") : t("rate.back")}
            </button>
            {edit ? (
              <button type="button" className="pill pill--quiet" onClick={cancelEdit}>
                {t("rate.editCancel")}
              </button>
            ) : null}
          </div>
          <button
            type="submit"
            className="pill pill--solid"
            disabled={rating === null || busy}
            aria-keyshortcuts="Enter"
          >
            {edit ? t("rate.editSave") : t("rate.next")}
            {ratingLabel ? <span className="sr-only">: {ratingLabel}</span> : null}
            <Icon name="arrowRight" />
          </button>
        </div>
        <InlineError error={inline} />
      </form>
    </div>
  );
}
