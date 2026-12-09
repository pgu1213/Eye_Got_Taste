"use client";

import { type FormEvent, useEffect, useRef, useState } from "react";
import { type ApiFailure, api, toFailure, unwrap } from "@/api/client";
import { RefImage } from "@/components/RefImage";
import {
  EmptyState,
  ErrorState,
  InlineError,
  Loading,
} from "@/components/States";
import { useToast } from "@/components/Toast";
import { t } from "@/lib/i18n";
import { useResource } from "@/lib/useResource";

/** 주석 모드. 다른 주석자의 답과 모델의 값은 받지도 보여 주지도 않는다. */
export function AdminAnnotate() {
  const toast = useToast();
  const [round, setRound] = useState(1);
  const data = useResource(
    () =>
      unwrap(
        api.GET("/api/v1/admin/annotation/next", {
          params: { query: { round } },
        }),
      ),
    [round],
  );
  const [values, setValues] = useState<Record<string, number | null>>({});
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiFailure | null>(null);
  const started = useRef(Date.now());
  const refId = data.status === "ok" ? data.data.reference?.id : undefined;

  useEffect(() => {
    setValues({});
    started.current = Date.now();
  }, [refId]);

  const head = (
    <>
      <h1 className="admin__title">{t("admin.annotTitle")}</h1>
      <p className="muted measure annot__lead">{t("admin.annotLead")}</p>
      <div className="admin-filters">
        <div className="field">
          <label htmlFor="round">{t("admin.annotRound")}</label>
          <select
            id="round"
            className="select"
            value={round}
            onChange={(e) => setRound(Number(e.target.value))}
          >
            {[1, 2, 3].map((r) => (
              <option key={r} value={r}>
                {r}
              </option>
            ))}
          </select>
        </div>
      </div>
    </>
  );

  if (data.status === "error")
    return <ErrorState error={data.error} onRetry={data.reload} />;
  if (data.status === "loading")
    return (
      <>
        {head}
        <Loading />
      </>
    );
  const n = data.data;
  if (!n.reference) {
    return (
      <>
        {head}
        <EmptyState title={t("admin.annotDone")} />
      </>
    );
  }
  const reference = n.reference;

  const save = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      await unwrap(
        api.POST("/api/v1/admin/annotation", {
          body: {
            reference_id: reference.id,
            round: n.round,
            guideline_version: n.guideline_version,
            seconds_spent:
              Math.round((Date.now() - started.current) / 100) / 10,
            values: n.attributes.map((a) => ({
              attribute_id: a.id,
              value: values[a.id] ?? null,
            })),
          },
        }),
      );
      toast(t("admin.saved"));
      data.reload();
    } catch (x) {
      setErr(toFailure(x));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      {head}
      <form className="annot" onSubmit={save}>
        <div className="annot__stage" data-neutral-zone="">
          <RefImage
            image={reference}
            alt={t("admin.annotAlt")}
            fit="contain"
            eager
            sizes="(min-width: 960px) 45vw, 100vw"
          />
          <p className="mono annot__progress">
            {t("admin.annotProgress", { done: n.done, total: n.total })}
          </p>
        </div>
        <div className="annot__fields">
          {n.attributes.map((a) => (
            <fieldset key={a.id} className="annot__attr">
              <legend>{a.label.ko}</legend>
              <p className="muted annot__def">{a.definition.ko}</p>
              <div className="annot__scale">
                <div className="annot__poles" aria-hidden="true">
                  <span>1 {a.poles.low?.ko ?? ""}</span>
                  <span>{a.poles.high?.ko ?? ""} 5</span>
                </div>
                <div
                  className="seg annot__seg"
                  role="radiogroup"
                  aria-label={`${a.label.ko}: 1 ${a.poles.low?.ko ?? ""}, 5 ${a.poles.high?.ko ?? ""}`}
                >
                  {[1, 2, 3, 4, 5].map((v) => (
                    <button
                      key={v}
                      type="button"
                      role="radio"
                      aria-checked={values[a.id] === v}
                      onClick={() => setValues((s) => ({ ...s, [a.id]: v }))}
                    >
                      {v}
                    </button>
                  ))}
                </div>
                <button
                  type="button"
                  className="btn btn--quiet btn--sm annot__unsure"
                  aria-pressed={values[a.id] === null}
                  onClick={() => setValues((s) => ({ ...s, [a.id]: null }))}
                >
                  {t("admin.annotUnsure")}
                </button>
              </div>
              {a.guideline ? (
                <details className="annot__guide">
                  <summary>{t("admin.annotGuideline")}</summary>
                  <pre tabIndex={0}>{a.guideline}</pre>
                </details>
              ) : null}
            </fieldset>
          ))}
          <div className="annot__submit">
            <button type="submit" className="btn" disabled={busy}>
              {t("admin.annotSave")}
            </button>
            <InlineError error={err} />
          </div>
        </div>
      </form>
    </>
  );
}
