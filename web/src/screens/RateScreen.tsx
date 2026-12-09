"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  type FormEvent,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  type ApiFailure,
  api,
  type Schemas,
  toFailure,
  unwrap,
} from "@/api/client";
import { Progress } from "@/components/EvalShell";
import { Icon } from "@/components/Icon";
import { RefImage } from "@/components/RefImage";
import {
  EmptyState,
  ErrorState,
  InlineError,
  Loading,
} from "@/components/States";
import { useToast } from "@/components/Toast";
import { type MsgKey, t } from "@/lib/i18n";

type Session = Schemas["SessionOut"];
type Next = Schemas["NextOut"];
type Chip = Schemas["ChipOut"];
type Resp = Schemas["ResponseOut"];

const SCALE = [-2, -1, 0, 1, 2] as const;
const FLAG_REASONS = [
  "flagInappropriate",
  "flagBroken",
  "flagRights",
  "flagOther",
] as const;

const chipKey = (c: { attribute: string; pole: string }) =>
  `${c.attribute}|${c.pole}`;

function isTyping(el: EventTarget | null): boolean {
  if (!(el instanceof HTMLElement)) return false;
  const tag = el.tagName;
  return (
    tag === "INPUT" ||
    tag === "TEXTAREA" ||
    tag === "SELECT" ||
    el.isContentEditable
  );
}

export function RateScreen({
  sessionId,
  layout = "panel",
}: {
  sessionId: string;
  layout?: "panel" | "stage" | "ledger";
}) {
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
  const [imgState, setImgState] = useState<"loading" | "loaded" | "error">(
    "loading",
  );
  const [flagOpen, setFlagOpen] = useState(false);
  const [flagReason, setFlagReason] =
    useState<(typeof FLAG_REASONS)[number]>("flagInappropriate");
  const [edit, setEdit] = useState<{ list: Resp[]; index: number } | null>(
    null,
  );
  const [finishing, setFinishing] = useState(false);
  const [ledger, setLedger] = useState<Resp[]>([]);
  const headingRef = useRef<HTMLHeadingElement>(null);

  const resetAnswer = useCallback(() => {
    setRating(null);
    setPicked(new Set());
    setFreeText("");
    setFlagOpen(false);
    setInline(null);
  }, []);

  const loadCurrent = useCallback(async () => {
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
    if (s.state !== "finished" && n.kind === "pair") {
      setItem(null);
      router.replace(`/s/${sessionId}/compare`);
      return;
    }
    setSession(s);
    setItem(n);
    if (layout === "ledger") {
      unwrap(
        api.GET("/api/v1/sessions/{session_id}/history", {
          params: { path: { session_id: sessionId }, query: { limit: 8 } },
        }),
      )
        .then((h) => setLedger(h.items))
        .catch(() => setLedger([]));
    }
  }, [layout, router, sessionId]);

  useEffect(() => {
    loadCurrent().catch((e: unknown) => setFatal(toFailure(e)));
  }, [loadCurrent]);

  const current: Resp | null = edit ? (edit.list[edit.index] ?? null) : null;
  const image = current
    ? current.image
    : item?.kind === "reference"
      ? item.reference
      : null;
  const chips: Chip[] =
    (current ? current.chips : item?.kind === "reference" ? item.chips : []) ??
    [];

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
    () =>
      chips
        .filter((c) => picked.has(chipKey(c)))
        .map((c) => ({ attribute: c.attribute, pole: c.pole })),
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
            params: {
              path: { session_id: sessionId, response_id: current.id },
            },
            body: {
              rating,
              reasons: reasonsBody(),
              free_text: freeText.trim() || null,
            },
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
  }, [
    afterAnswer,
    busy,
    current,
    freeText,
    handleFailure,
    item,
    rating,
    reasonsBody,
    sessionId,
  ]);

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
                params: {
                  path: { session_id: sessionId },
                  query: { limit: 20 },
                },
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

  const openEditAt = useCallback(
    async (index: number) => {
      if (busy) return;
      setInline(null);
      try {
        const list = (
          await unwrap(
            api.GET("/api/v1/sessions/{session_id}/history", {
              params: { path: { session_id: sessionId }, query: { limit: 20 } },
            }),
          )
        ).items;
        const target = list[index];
        if (!target || target.kind === "pair") return;
        setEdit({ list, index });
        setRating(target.rating ?? null);
        setPicked(new Set(target.reasons.map(chipKey)));
        setFreeText(target.free_text ?? "");
        setFlagOpen(false);
      } catch (e) {
        setInline(toFailure(e));
      }
    },
    [busy, sessionId],
  );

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
        api.POST("/api/v1/sessions/{session_id}/finish", {
          params: { path: { session_id: sessionId } },
        }),
      );
      router.push(
        out.profile_version_id ? `/p/${out.profile_version_id}` : "/me",
      );
    } catch (e) {
      setFinishing(false);
      setInline(toFailure(e));
    }
  }, [router, sessionId]);

  // 키보드: 1~5 평가, Enter 다음, S 건너뛰기, ← 이전 답, Esc 닫기
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === "Escape") {
        if (flagOpen) setFlagOpen(false);
        else if (edit) cancelEdit();
        return;
      }
      if (isTyping(e.target) || flagOpen) return;
      const target = e.target instanceof HTMLElement ? e.target : null;
      if (/^[1-5]$/.test(e.key)) {
        e.preventDefault();
        setRating(Number(e.key) - 3);
        return;
      }
      if (e.key === "Enter") {
        const onOtherControl =
          target &&
          target.closest("button, a, summary") &&
          !target.closest(".scale__btn");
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
  }, [cancelEdit, edit, flagOpen, openEdit, skip, submit]);

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    void submit();
  };

  const guidance = session?.guidance;
  const ratingLabel = useMemo(
    () => (rating === null ? null : t(`rate.s${rating}` as MsgKey)),
    [rating],
  );

  if (fatal) {
    if (fatal.code === "session_finished") {
      return (
        <div className="wrap">
          <EmptyState as="h1" title={t("rate.sessionFinished")}>
            <Link
              className="btn"
              href={
                session?.finished_version_id
                  ? `/p/${session.finished_version_id}`
                  : "/me"
              }
            >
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
          <Link
            className="btn"
            href={
              session.finished_version_id
                ? `/p/${session.finished_version_id}`
                : "/me"
            }
          >
            {t("rate.toCollection")}
          </Link>
        </EmptyState>
      </div>
    );
  }

  const progress = (
    <Progress
      ratings={session.counts.ratings}
      min={session.finish_min_ratings}
      limit={session.rating_limit}
    />
  );

  const endActions = (
    <div className="actions">
      {guidance?.finish_available ? (
        <button
          type="button"
          className="btn"
          onClick={finish}
          disabled={finishing}
        >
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

  const credit = image ? (
    image.source_url ? (
      <a
        className="rate__credit"
        href={image.source_url}
        target="_blank"
        rel="noreferrer"
      >
        {t("rate.source", { name: image.source ?? image.id })}
        <Icon name="external" />
      </a>
    ) : (
      <span className="rate__credit">
        {t("rate.source", { name: image.source ?? image.id })}
      </span>
    )
  ) : null;

  const stage = (
    <div className="rate__stage">
      <div className="rate__frame" data-ref-id={image?.id}>
        {image ? (
          <RefImage
            key={image.id}
            image={image}
            alt={t("rate.imageAlt")}
            fit="contain"
            eager
            sizes="(min-width: 960px) 60vw, 100vw"
            showMessages
            onState={setImgState}
          />
        ) : null}
      </div>
      <div className="rate__under">
        {credit}
        <button
          type="button"
          className="btn btn--quiet btn--sm"
          aria-expanded={flagOpen}
          aria-controls="flag-form"
          onClick={() => setFlagOpen((v) => !v)}
        >
          <Icon name="flag" />
          {t("rate.flag")}
        </button>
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
            <button
              type="button"
              className="btn btn--sm"
              onClick={sendFlag}
              disabled={busy}
            >
              {t("rate.flagSend")}
            </button>
            <button
              type="button"
              className="btn btn--ghost btn--sm"
              onClick={() => setFlagOpen(false)}
            >
              {t("rate.flagCancel")}
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );

  const editNote = edit ? (
    <div className="eval-note" role="status">
      <strong>{t("rate.editing")}</strong>
      <span>
        {current?.kind === "skip"
          ? t("rate.editSkipped")
          : t("rate.editingBody")}
      </span>
    </div>
  ) : null;

  const question = (
    <h1 className="rate__question" ref={headingRef} tabIndex={-1}>
      {t("rate.question")}
    </h1>
  );

  const scale = (
    <fieldset className="scale">
      <legend className="sr-only">{t("rate.scaleLegend")}</legend>
      <div className="scale__row">
        {SCALE.map((v, i) => (
          <button
            key={v}
            type="button"
            className="scale__btn"
            aria-pressed={rating === v}
            onClick={() => setRating(v)}
            disabled={imgState === "error" && !edit}
          >
            <span className="scale__value">
              {v > 0 ? `+${v}` : v < 0 ? `−${-v}` : "0"}
            </span>
            <span className="scale__label">{t(`rate.s${v}` as MsgKey)}</span>
            <span className="scale__key" aria-hidden="true">
              {i + 1}
            </span>
          </button>
        ))}
      </div>
    </fieldset>
  );

  const reasons =
    rating !== null ? (
      <fieldset className="reasons">
        <legend>
          {t("rate.reasonsTitle")}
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
                  {c.text.ko}
                </button>
              </li>
            );
          })}
        </ul>
        <div className="field">
          <label htmlFor="free-text">{t("rate.freeText")}</label>
          <input
            id="free-text"
            className="input"
            type="text"
            maxLength={2000}
            value={freeText}
            placeholder={t("rate.freeTextPlaceholder")}
            onChange={(e) => setFreeText(e.target.value)}
          />
        </div>
      </fieldset>
    ) : null;

  const actions = (
    <div className="rate__actions">
      <button
        type="submit"
        className="btn btn--block"
        disabled={rating === null || busy}
      >
        {edit
          ? t("rate.editSave")
          : rating !== null && picked.size === 0 && !freeText.trim()
            ? t("rate.nextNoReason")
            : t("rate.next")}
        {ratingLabel ? <span className="sr-only">: {ratingLabel}</span> : null}
        <kbd aria-hidden="true">Enter</kbd>
      </button>
      <div className="rate__secondary">
        {edit ? (
          <>
            <button
              type="button"
              className="btn btn--ghost btn--sm"
              onClick={cancelEdit}
            >
              {t("rate.editCancel")}
            </button>
            <button
              type="button"
              className="btn btn--quiet btn--sm"
              onClick={openEdit}
              disabled={busy}
            >
              <Icon name="arrowLeft" />
              {t("rate.back")}
            </button>
          </>
        ) : (
          <>
            <button
              type="button"
              className={`btn btn--sm ${imgState === "error" ? "" : "btn--ghost"}`}
              onClick={skip}
              disabled={busy}
            >
              {t("rate.skip")}
              <kbd aria-hidden="true">S</kbd>
            </button>
            <button
              type="button"
              className="btn btn--quiet btn--sm"
              onClick={openEdit}
              disabled={busy}
            >
              <Icon name="arrowLeft" />
              {t("rate.back")}
            </button>
          </>
        )}
      </div>
      <InlineError error={inline} />
    </div>
  );

  const guide =
    !edit && guidance?.finish_recommended ? (
      <div className="eval-note">
        <span>{t("rate.finishHint")}</span>
        {endActions}
      </div>
    ) : !edit && guidance?.interim_recommended ? (
      <div className="eval-note">
        <span>{t("rate.interimHint")}</span>
        {endActions}
      </div>
    ) : null;

  const keys = <p className="keys">{t("rate.keys")}</p>;

  if (layout === "stage") {
    return (
      <div className="wrap">
        <div className="rate__progress-row">{progress}</div>
        <form className="rate rate--stage" onSubmit={onSubmit} aria-busy={busy}>
          {editNote}
          {question}
          {stage}
          {scale}
          {reasons}
          {actions}
          {guide}
          {keys}
        </form>
      </div>
    );
  }

  if (layout === "ledger") {
    return (
      <div className="wrap">
        <div className="rate__progress-row">{progress}</div>
        <form
          className="rate rate--ledger"
          onSubmit={onSubmit}
          aria-busy={busy}
        >
          <Ledger
            items={ledger}
            activeId={current?.id ?? null}
            onPick={(i) => void openEditAt(i)}
          />
          {stage}
          <div className="rate__panel">
            {editNote}
            {question}
            {scale}
            {reasons}
            {actions}
            {guide}
            {keys}
          </div>
        </form>
      </div>
    );
  }

  return (
    <div className="wrap">
      <div className="rate__progress-row">{progress}</div>
      <form className="rate" onSubmit={onSubmit} aria-busy={busy}>
        {stage}
        <div className="rate__panel">
          {editNote}
          {question}
          {scale}
          {reasons}
          {actions}
          {guide}
          {keys}
        </div>
      </form>
    </div>
  );
}

/** 최근에 답한 이미지 기록 (대안 R-A). 누르면 그 답을 고친다. */
function Ledger({
  items,
  activeId,
  onPick,
}: {
  items: Resp[];
  activeId: string | null;
  onPick: (index: number) => void;
}) {
  return (
    <nav className="ledger" aria-label={t("rate.ledgerTitle")}>
      <p className="ledger__title">{t("rate.ledgerTitle")}</p>
      {items.length === 0 ? (
        <p className="ledger__empty">{t("rate.ledgerEmpty")}</p>
      ) : (
        <ol className="ledger__list">
          {items.map((r, i) =>
            r.kind === "pair" || !r.image ? null : (
              <li key={r.id}>
                <button
                  type="button"
                  className="ledger__item"
                  aria-current={activeId === r.id ? "true" : undefined}
                  onClick={() => onPick(i)}
                >
                  <img
                    src={r.image.url_480}
                    alt=""
                    width={48}
                    height={48}
                    loading="lazy"
                  />
                  <span className="ledger__seq">
                    {String(r.seq).padStart(3, "0")}
                  </span>
                  <span className="ledger__val">
                    {r.kind === "skip"
                      ? t("rate.ledgerSkip")
                      : r.rating !== null && r.rating !== undefined
                        ? r.rating > 0
                          ? `+${r.rating}`
                          : r.rating < 0
                            ? `−${-r.rating}`
                            : "0"
                        : ""}
                  </span>
                  <span className="sr-only">{t("rate.ledgerEdit")}</span>
                </button>
              </li>
            ),
          )}
        </ol>
      )}
    </nav>
  );
}
