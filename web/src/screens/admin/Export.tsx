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
import { InlineError } from "@/components/States";
import { t } from "@/lib/i18n";

export function AdminExport() {
  const [out, setOut] = useState<Schemas["KbChangesOut"] | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiFailure | null>(null);
  const run = async () => {
    setBusy(true);
    setErr(null);
    try {
      setOut(await unwrap(api.GET("/api/v1/admin/export/kb-changes")));
    } catch (e) {
      setErr(toFailure(e));
    } finally {
      setBusy(false);
    }
  };
  const href = out
    ? `data:text/plain;charset=utf-8,${encodeURIComponent(out.content)}`
    : undefined;
  return (
    <>
      <h1 className="admin__title">{t("admin.exportTitle")}</h1>
      <p className="muted measure annot__lead">{t("admin.exportLead")}</p>
      <div className="actions">
        <button type="button" className="btn" onClick={run} disabled={busy}>
          {t("admin.exportRun")}
        </button>
        {out && href ? (
          <a className="btn btn--ghost" href={href} download={out.filename}>
            <Icon name="download" />
            {t("admin.download")} <span className="mono">{out.filename}</span>
          </a>
        ) : null}
      </div>
      <InlineError error={err} />
      {out ? (
        <pre className="brief export__pre" tabIndex={0}>
          {out.content}
        </pre>
      ) : null}
    </>
  );
}
