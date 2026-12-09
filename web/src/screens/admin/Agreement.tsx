"use client";

import { useState } from "react";
import { api, unwrap } from "@/api/client";
import { EmptyState, ErrorState, Loading } from "@/components/States";
import { t } from "@/lib/i18n";
import { useResource } from "@/lib/useResource";
import { show } from "./Overview";

type Row = {
  id: string;
  label?: { ko: string };
  alpha: number | null;
  ci_low: number | null;
  ci_high: number | null;
  n_items: number;
  n_annotators: number;
  missing_rate: number | null;
  human_vs_current: number | null;
  decision: string;
};

export function AdminAgreement() {
  const [round, setRound] = useState(1);
  const data = useResource(
    () =>
      unwrap(
        api.GET("/api/v1/admin/agreement", { params: { query: { round } } }),
      ),
    [round],
  );
  return (
    <>
      <h1 className="admin__title">{t("admin.agreeTitle")}</h1>
      <p className="muted measure annot__lead">{t("admin.agreeLead")}</p>
      <div className="admin-filters">
        <div className="field">
          <label htmlFor="agree-round">{t("admin.annotRound")}</label>
          <select
            id="agree-round"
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
      {data.status === "error" ? (
        <ErrorState error={data.error} onRetry={data.reload} as="h2" />
      ) : data.status === "loading" ? (
        <Loading />
      ) : data.data.status === "no_annotations" ? (
        <EmptyState title={t("admin.agreeNone")} />
      ) : (
        <>
          {data.data.status === "insufficient" ? (
            <p className="notice">{t("admin.agreeInsufficient")}</p>
          ) : null}
          <div
            className="table-wrap"
            tabIndex={0}
            role="region"
            aria-label={t("admin.agreeTitle")}
          >
            <table className="table">
              <caption className="sr-only">{t("admin.agreeTitle")}</caption>
              <thead>
                <tr>
                  <th scope="col">{t("admin.colAttr")}</th>
                  <th scope="col" className="num">
                    {t("admin.colAlpha")}
                  </th>
                  <th scope="col" className="num">
                    {t("admin.colCi")}
                  </th>
                  <th scope="col" className="num">
                    {t("admin.colItems")}
                  </th>
                  <th scope="col" className="num">
                    {t("admin.colAnnot")}
                  </th>
                  <th scope="col" className="num">
                    {t("admin.colMissing")}
                  </th>
                  <th scope="col" className="num">
                    {t("admin.colHuman")}
                  </th>
                  <th scope="col">{t("admin.colDecision")}</th>
                </tr>
              </thead>
              <tbody>
                {(data.data.attributes as Row[]).map((a) => (
                  <tr key={a.id}>
                    <th scope="row">{a.label?.ko ?? a.id}</th>
                    <td className="num">{show(a.alpha)}</td>
                    <td className="num">
                      {show(a.ci_low)}~{show(a.ci_high)}
                    </td>
                    <td className="num">{a.n_items}</td>
                    <td className="num">{a.n_annotators}</td>
                    <td className="num">{show(a.missing_rate)}</td>
                    <td className="num">{show(a.human_vs_current)}</td>
                    <td>{a.decision}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  );
}
