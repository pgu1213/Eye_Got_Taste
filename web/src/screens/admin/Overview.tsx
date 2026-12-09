"use client";

import { api, unwrap } from "@/api/client";
import { ErrorState, Loading } from "@/components/States";
import { t } from "@/lib/i18n";
import { useResource } from "@/lib/useResource";

export function show(v: unknown): string {
  if (v === null || v === undefined) return "-";
  if (typeof v === "number")
    return Number.isInteger(v) ? String(v) : v.toFixed(3);
  if (typeof v === "string" || typeof v === "boolean") return String(v);
  return JSON.stringify(v);
}

function KV({ obj }: { obj: Record<string, unknown> }) {
  const entries = Object.entries(obj);
  if (!entries.length) return <p className="muted">-</p>;
  return (
    <dl className="kv">
      {entries.map(([k, v]) => (
        <div key={k}>
          <dt className="mono">{k}</dt>
          <dd className="mono">{show(v)}</dd>
        </div>
      ))}
    </dl>
  );
}

export function AdminOverview() {
  const data = useResource(() => unwrap(api.GET("/api/v1/admin/overview")), []);
  const head = <h1 className="admin__title">{t("admin.overview")}</h1>;
  if (data.status === "error")
    return <ErrorState error={data.error} onRetry={data.reload} />;
  if (data.status === "loading")
    return (
      <>
        {head}
        <Loading />
      </>
    );
  const o = data.data;
  const counts: [string, string][] = [
    [t("admin.pendingConcepts"), String(o.pending_concepts)],
    [t("admin.openFlags"), String(o.open_flags)],
    [t("admin.excluded"), String(o.excluded_references)],
    [t("admin.vlmCalls"), String(o.vlm_calls)],
    [t("admin.vlmCost"), `$${o.vlm_cost_usd.toFixed(2)}`],
    [t("admin.users"), String(o.users)],
    [t("admin.sessions"), String(o.sessions)],
  ];
  return (
    <>
      {head}
      <table className="table admin-counts">
        <caption className="sr-only">{t("admin.overview")}</caption>
        <tbody>
          {counts.map(([k, v]) => (
            <tr key={k}>
              <th scope="row">{k}</th>
              <td className="num">{v}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <section className="section" aria-labelledby="rel-title">
        <h2 id="rel-title">{t("admin.release")}</h2>
        <KV obj={o.release} />
      </section>
      <section className="section" aria-labelledby="met-title">
        <h2 id="met-title">{t("admin.metrics")}</h2>
        <KV obj={o.metrics} />
      </section>
      <section className="section" aria-labelledby="nm-title">
        <h2 id="nm-title">{t("admin.notMeasured")}</h2>
        {o.not_measured.length ? (
          <ul className="plain-list">
            {o.not_measured.map((n, i) => (
              <li key={i} className="mono">
                {show(n)}
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted">-</p>
        )}
      </section>
    </>
  );
}
