"use client";

import { useState } from "react";
import {
  type ApiFailure,
  api,
  type Schemas,
  toFailure,
  unwrap,
} from "@/api/client";
import {
  EmptyState,
  ErrorState,
  InlineError,
  Loading,
} from "@/components/States";
import { TierTag } from "@/components/Tags";
import { useToast } from "@/components/Toast";
import { t, tMaybe } from "@/lib/i18n";
import { useResource } from "@/lib/useResource";

type Concept = Schemas["AdminConcept"];
const KINDS = ["", "style", "attribute", "perception", "domain"] as const;
const STATUSES = ["", "reviewed", "draft", "candidate"] as const;

function Row({ c, onSaved }: { c: Concept; onSaved: (c: Concept) => void }) {
  const toast = useToast();
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiFailure | null>(null);
  const decide = async (decision: "approve" | "hold" | "reject") => {
    setBusy(true);
    setErr(null);
    try {
      await unwrap(
        api.POST("/api/v1/admin/concepts/{concept_id}/review", {
          params: { path: { concept_id: c.id } },
          body: { decision, note: note.trim() || null },
        }),
      );
      onSaved({ ...c, last_decision: decision });
      setNote("");
      toast(t("admin.saved"));
    } catch (e) {
      setErr(toFailure(e));
    } finally {
      setBusy(false);
    }
  };
  const noteId = `note-${c.id}`;
  return (
    <li className="admin-row">
      <div className="admin-row__main">
        <p className="admin-row__title">
          {c.label.ko} <span className="muted">{c.label.en}</span>
        </p>
        <div className="tag-row">
          <span className="tag">
            {tMaybe(`concept.kind_${c.kind}`, c.kind)}
          </span>
          <span className="tag">{c.status}</span>
          <TierTag tier={c.tier} />
          {c.reference_count !== null && c.reference_count !== undefined ? (
            <span className="tag">
              {t("admin.refCount", { n: c.reference_count })}
            </span>
          ) : null}
          {c.last_decision ? (
            <span className="tag tag--solid">
              {t("admin.lastDecision", {
                d: tMaybe(`admin.${c.last_decision}`, c.last_decision),
              })}
            </span>
          ) : null}
        </div>
        <p className="mono muted admin-row__meta">
          {c.id}
          {c.aat_id ? ` · AAT ${c.aat_id}` : ""} · {c.sources.length}
        </p>
      </div>
      <div className="admin-row__act">
        <div className="field">
          <label htmlFor={noteId}>{t("admin.note")}</label>
          <input
            id={noteId}
            className="input"
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </div>
        <div className="actions">
          <button
            type="button"
            className="btn btn--sm"
            disabled={busy}
            onClick={() => decide("approve")}
          >
            {t("admin.approve")}
          </button>
          <button
            type="button"
            className="btn btn--ghost btn--sm"
            disabled={busy}
            onClick={() => decide("hold")}
          >
            {t("admin.hold")}
          </button>
          <button
            type="button"
            className="btn btn--ghost btn--sm"
            disabled={busy}
            onClick={() => decide("reject")}
          >
            {t("admin.reject")}
          </button>
        </div>
        <InlineError error={err} />
      </div>
    </li>
  );
}

export function AdminConcepts() {
  const [kind, setKind] = useState<string>("");
  const [status, setStatus] = useState<string>("");
  const data = useResource(
    () =>
      unwrap(
        api.GET("/api/v1/admin/concepts", {
          params: {
            query: { kind: kind || undefined, status: status || undefined },
          },
        }),
      ),
    [kind, status],
  );
  return (
    <>
      <h1 className="admin__title">{t("admin.concepts")}</h1>
      <div className="admin-filters">
        <div className="field">
          <label htmlFor="f-kind">{t("admin.filterKind")}</label>
          <select
            id="f-kind"
            className="select"
            value={kind}
            onChange={(e) => setKind(e.target.value)}
          >
            {KINDS.map((k) => (
              <option key={k} value={k}>
                {k ? tMaybe(`concept.kind_${k}`, k) : t("admin.all")}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="f-status">{t("admin.filterStatus")}</label>
          <select
            id="f-status"
            className="select"
            value={status}
            onChange={(e) => setStatus(e.target.value)}
          >
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                {s || t("admin.all")}
              </option>
            ))}
          </select>
        </div>
      </div>
      {data.status === "error" ? (
        <ErrorState error={data.error} onRetry={data.reload} as="h2" />
      ) : data.status === "loading" ? (
        <Loading />
      ) : data.data.items.length === 0 ? (
        <EmptyState title="-" />
      ) : (
        <ul className="admin-list">
          {data.data.items.map((c) => (
            <Row
              key={c.id}
              c={c}
              onSaved={(n) =>
                data.set({
                  items: data.data.items.map((x) => (x.id === n.id ? n : x)),
                })
              }
            />
          ))}
        </ul>
      )}
    </>
  );
}
