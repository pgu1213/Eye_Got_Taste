"use client";

import Link from "next/link";
import { api, unwrap } from "@/api/client";
import { Icon } from "@/components/Icon";
import { RefImage } from "@/components/RefImage";
import { ErrorState, Loading } from "@/components/States";
import { StatusTag, StrengthTag, TierTag } from "@/components/Tags";
import { fmtNum, fmtSigned, t } from "@/lib/i18n";
import { useResource } from "@/lib/useResource";

export function ClusterScreen({
  versionId,
  clusterId,
}: {
  versionId: string;
  clusterId: string;
}) {
  const data = useResource(
    () =>
      unwrap(
        api.GET("/api/v1/profile-versions/{version_id}/clusters/{cluster_id}", {
          params: { path: { version_id: versionId, cluster_id: clusterId } },
        }),
      ),
    [versionId, clusterId],
  );

  const back = (
    <Link className="back-link" href={`/p/${versionId}`}>
      <Icon name="arrowLeft" />
      {t("cluster.back")}
    </Link>
  );

  if (data.status === "error") {
    return (
      <div className="wrap">
        {back}
        <ErrorState error={data.error} onRetry={data.reload} />
      </div>
    );
  }
  if (data.status === "loading") {
    return (
      <div className="wrap">
        <div className="page-head">
          {back}
          <h1 className="sr-only">{t("state.loading")}</h1>
        </div>
        <Loading />
      </div>
    );
  }

  const d = data.data;
  const c = d.cluster;
  const avoid = c.kind === "avoid";
  const maxReason = Math.max(1, ...d.reasons.map((r) => r.count));
  const maxPair = Math.max(1, ...d.pairs.map((r) => r.count));

  return (
    <div className="wrap">
      <header className="page-head">
        {back}
        <h1>{c.title.ko}</h1>
        <p className="detail__en">{c.title.en}</p>
        <div className="tag-row">
          <StrengthTag value={c.display_tier} />
          <StatusTag value={c.status} />
          {avoid ? (
            <span className="tag">{t("collection.avoidTitle")}</span>
          ) : null}
          {c.carried_over ? (
            <span className="tag">{t("collection.carried")}</span>
          ) : null}
          {c.ai_only ? (
            <span className="tag tag--tier-A">{t("collection.aiOnly")}</span>
          ) : null}
        </div>
        <p className="page-head__meta mono">
          {t("collection.size", { n: c.size })} ·{" "}
          {t("collection.stability", { v: fmtNum(c.stability) })}
        </p>
      </header>

      <section className="section" aria-labelledby="attrs-title">
        <header>
          <h2 id="attrs-title">{t("cluster.attributes")}</h2>
          <p>{t("cluster.attributesLead")}</p>
        </header>
        <ul className="evidence-list">
          {c.attributes.map((a, i) => (
            <li key={`${a.id}-${a.pole}`} className="evidence-row">
              <div className="evidence-row__main">
                <span className="evidence-row__label">{a.label.ko}</span>
                <span className="evidence-row__pole">
                  {avoid ? (
                    a.pole_label.ko
                  ) : (
                    <span
                      className="mark mark--draw"
                      style={{ ["--i" as string]: i }}
                    >
                      {a.pole_label.ko}
                    </span>
                  )}{" "}
                  <span className="muted">{t("home.sampleSide")}</span>
                </span>
              </div>
              <div className="evidence-row__facts mono">
                <span>
                  {t("cluster.agree", { pct: Math.round(a.agree_share * 100) })}
                </span>
                <span>{t("cluster.effect", { v: fmtNum(a.effect) })}</span>
                <span>{t("cluster.basis", { n: a.n })}</span>
              </div>
              <div className="evidence-row__tier">
                <TierTag tier={a.tier} label={a.tier_label} />
                <a href="#evidence" className="evidence-row__link">
                  {t("cluster.seeEvidence")}
                </a>
                <Link
                  className="evidence-row__link"
                  href={`/concept/${encodeURIComponent(a.id)}`}
                >
                  {t("cluster.concept")}
                </Link>
              </div>
            </li>
          ))}
        </ul>
      </section>

      <section
        className="section"
        id="evidence"
        aria-labelledby="evidence-title"
        tabIndex={-1}
      >
        <header>
          <h2 id="evidence-title">{t("cluster.evidence")}</h2>
          <p>{t("cluster.evidenceLead")}</p>
        </header>
        <ul className="evidence-grid">
          {d.members.map((m, j) => (
            <li key={m.image.id}>
              <RefImage
                image={m.image}
                alt={t("cluster.imageAlt", {
                  j: j + 1,
                  v: fmtSigned(m.rating),
                })}
              />
              <span className="evidence-grid__cap mono">
                {t("cluster.rating", { v: fmtSigned(m.rating) })}
                <span className="muted">{m.image.id}</span>
              </span>
            </li>
          ))}
        </ul>
      </section>

      <div className="detail__split">
        <section className="section" aria-labelledby="reasons-title">
          <header>
            <h2 id="reasons-title">{t("cluster.reasons")}</h2>
            <p>{t("cluster.reasonsLead")}</p>
          </header>
          {d.reasons.length === 0 ? (
            <p className="muted">{t("cluster.reasonsEmpty")}</p>
          ) : (
            <ul className="count-list">
              {d.reasons.map((r) => (
                <li key={`${r.attribute}-${r.pole}`}>
                  <span>{r.pole_label.ko}</span>
                  <span className="count-list__bar" aria-hidden="true">
                    <span
                      style={{ width: `${(r.count / maxReason) * 100}%` }}
                    />
                  </span>
                  <span className="mono">
                    {t("cluster.times", { n: r.count })}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>
        <section className="section" aria-labelledby="pairs-title">
          <header>
            <h2 id="pairs-title">{t("cluster.pairs")}</h2>
            <p>{t("cluster.pairsLead")}</p>
          </header>
          {d.pairs.length === 0 ? (
            <p className="muted">{t("cluster.pairsEmpty")}</p>
          ) : (
            <ul className="count-list">
              {d.pairs.map((r) => (
                <li key={`${r.attribute}-${r.pole}`}>
                  <span>{r.pole_label.ko}</span>
                  <span className="count-list__bar" aria-hidden="true">
                    <span style={{ width: `${(r.count / maxPair) * 100}%` }} />
                  </span>
                  <span className="mono">
                    {t("cluster.times", { n: r.count })}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>

      <section className="section" aria-labelledby="styles-title">
        <header>
          <h2 id="styles-title">{t("cluster.styles")}</h2>
          <p>{t("cluster.stylesLead")}</p>
        </header>
        {d.style_concepts.length === 0 ? (
          <p className="muted">{t("cluster.stylesEmpty")}</p>
        ) : (
          <ul className="style-list">
            {d.style_concepts.map((s) => (
              <li key={s.id}>
                <div className="style-list__head">
                  <h3>
                    <Link href={`/concept/${encodeURIComponent(s.id)}`}>
                      {s.label.ko}
                    </Link>
                  </h3>
                  <span className="detail__en">{s.label.en}</span>
                </div>
                <p className="mono style-list__count">
                  {t("cluster.styleCount", {
                    members: s.members,
                    n: s.members_with_term,
                  })}
                </p>
                <p>{s.evidence.ko}</p>
                <div className="actions">
                  <Link
                    className="btn btn--ghost btn--sm"
                    href={`/concept/${encodeURIComponent(s.id)}`}
                  >
                    {t("cluster.concept")}
                  </Link>
                  {s.aat_url ? (
                    <a
                      className="btn btn--quiet btn--sm"
                      href={s.aat_url}
                      target="_blank"
                      rel="noreferrer"
                    >
                      {t("cluster.aat")}
                      <Icon name="external" />
                    </a>
                  ) : null}
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
