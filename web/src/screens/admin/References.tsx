"use client";

import { useState } from "react";
import {
  type ApiFailure,
  api,
  type Schemas,
  toFailure,
  unwrap,
} from "@/api/client";
import { Icon } from "@/components/Icon";
import { RefImage } from "@/components/RefImage";
import {
  EmptyState,
  ErrorState,
  InlineError,
  Loading,
} from "@/components/States";
import { TierTag } from "@/components/Tags";
import { useToast } from "@/components/Toast";
import { t } from "@/lib/i18n";
import { useResource } from "@/lib/useResource";

type Ref = Schemas["AdminReference"];
type Filter = "" | "flagged" | "excluded";
const LIMIT = 24;

function Row({ r, onChange }: { r: Ref; onChange: (r: Ref) => void }) {
  const toast = useToast();
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiFailure | null>(null);
  const act = async (kind: "exclude" | "restore") => {
    setBusy(true);
    setErr(null);
    try {
      if (kind === "exclude") {
        await unwrap(
          api.POST("/api/v1/admin/references/{reference_id}/exclude", {
            params: { path: { reference_id: r.id } },
            body: { reason: reason.trim() },
          }),
        );
      } else {
        await unwrap(
          api.POST("/api/v1/admin/references/{reference_id}/restore", {
            params: { path: { reference_id: r.id } },
          }),
        );
      }
      onChange({ ...r, excluded: kind === "exclude" });
      setReason("");
      toast(t("admin.saved"));
    } catch (e) {
      setErr(toFailure(e));
    } finally {
      setBusy(false);
    }
  };
  const rid = `reason-${r.id}`;
  return (
    <li className="admin-ref">
      <RefImage image={r.image} alt={r.title || r.id} sizes="160px" />
      <div className="admin-ref__body">
        <p className="admin-row__title">{r.title || r.id}</p>
        <p className="muted admin-row__meta">
          {r.creator} ·{" "}
          <a href={r.source_url} target="_blank" rel="noreferrer">
            {r.source} <Icon name="external" />
          </a>
        </p>
        <div className="tag-row">
          <span className="tag">{r.license}</span>
          <span className="tag">{r.stratum}</span>
          {!r.displayable ? (
            <span className="tag">{t("admin.notDisplayable")}</span>
          ) : null}
          {r.excluded ? (
            <span className="tag tag--solid">{t("admin.excludedOnly")}</span>
          ) : null}
          {r.flags ? (
            <span className="tag tag--solid">
              {t("admin.flags", { n: r.flags })}
            </span>
          ) : null}
        </div>
        <details className="admin-ref__attrs">
          <summary className="mono">{r.id}</summary>
          <ul>
            {r.attributes.map((a) => (
              <li key={String(a.id)}>
                <span className="mono">{String(a.id)}</span>
                <span className="mono">
                  {a.value === null ? "-" : String(a.value)}
                </span>
                <TierTag tier={String(a.tier)} />
              </li>
            ))}
          </ul>
        </details>
        {r.excluded ? (
          <div className="actions">
            <button
              type="button"
              className="btn btn--ghost btn--sm"
              disabled={busy}
              onClick={() => act("restore")}
            >
              {t("admin.restore")}
            </button>
          </div>
        ) : (
          <div className="admin-ref__exclude">
            <div className="field">
              <label htmlFor={rid}>{t("admin.excludeReason")}</label>
              <input
                id={rid}
                className="input"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
            </div>
            <button
              type="button"
              className="btn btn--ghost btn--sm"
              disabled={busy || !reason.trim()}
              onClick={() => act("exclude")}
            >
              {t("admin.exclude")}
            </button>
          </div>
        )}
        <InlineError error={err} />
      </div>
    </li>
  );
}

export function AdminReferences() {
  const [filter, setFilter] = useState<Filter>("");
  const [offset, setOffset] = useState(0);
  const data = useResource(
    () =>
      unwrap(
        api.GET("/api/v1/admin/references", {
          params: {
            query: { offset, limit: LIMIT, filter: filter || undefined },
          },
        }),
      ),
    [filter, offset],
  );
  const opts: [Filter, string][] = [
    ["", t("admin.all")],
    ["flagged", t("admin.flagged")],
    ["excluded", t("admin.excludedOnly")],
  ];
  return (
    <>
      <h1 className="admin__title">{t("admin.references")}</h1>
      <div className="admin-filters">
        <div className="seg" role="group" aria-label={t("admin.refsFilter")}>
          {opts.map(([v, label]) => (
            <button
              key={v || "all"}
              type="button"
              aria-pressed={filter === v}
              onClick={() => {
                setFilter(v);
                setOffset(0);
              }}
            >
              {label}
            </button>
          ))}
        </div>
      </div>
      {data.status === "error" ? (
        <ErrorState error={data.error} onRetry={data.reload} as="h2" />
      ) : data.status === "loading" ? (
        <Loading />
      ) : data.data.items.length === 0 ? (
        <EmptyState title="-" />
      ) : (
        <>
          <ul className="admin-refs">
            {data.data.items.map((r) => (
              <Row
                key={r.id}
                r={r}
                onChange={(n) =>
                  data.set({
                    ...data.data,
                    items: data.data.items.map((x) => (x.id === n.id ? n : x)),
                  })
                }
              />
            ))}
          </ul>
          <div className="pager">
            <button
              type="button"
              className="btn btn--ghost btn--sm"
              disabled={offset === 0}
              onClick={() => setOffset(Math.max(0, offset - LIMIT))}
            >
              <Icon name="arrowLeft" />
              {t("admin.prev")}
            </button>
            <span className="mono">
              {t("admin.page", {
                from: offset + 1,
                to: Math.min(offset + LIMIT, data.data.total),
                total: data.data.total,
              })}
            </span>
            <button
              type="button"
              className="btn btn--ghost btn--sm"
              disabled={offset + LIMIT >= data.data.total}
              onClick={() => setOffset(offset + LIMIT)}
            >
              {t("admin.next")}
              <Icon name="arrowRight" />
            </button>
          </div>
        </>
      )}
    </>
  );
}
