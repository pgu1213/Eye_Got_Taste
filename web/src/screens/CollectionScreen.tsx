"use client";

import Link from "next/link";
import { api, type Schemas, unwrap } from "@/api/client";
import { Icon } from "@/components/Icon";
import { RefImage } from "@/components/RefImage";
import { EmptyState, ErrorState, Loading } from "@/components/States";
import { StatusTag, StrengthTag, TierTag } from "@/components/Tags";
import { fmtNum, t } from "@/lib/i18n";
import { useResource } from "@/lib/useResource";
import { FieldPlates, IndexList } from "@/screens/alts/CollectionAlts";

type Cluster = Schemas["ClusterSummary"];

function Plate({
  c,
  versionId,
  index,
  avoid,
}: {
  c: Cluster;
  versionId: string;
  index: number;
  avoid?: boolean;
}) {
  const href = `/p/${versionId}/c/${c.id}`;
  return (
    <article
      className={`plate${avoid ? " plate--avoid" : ""}`}
      aria-labelledby={`plate-${c.id}`}
    >
      <div className="plate__inner">
        <ul
          className="thumbs plate__images"
          style={{ ["--cols" as string]: avoid ? 3 : 2 }}
        >
          {c.images.slice(0, avoid ? 3 : 4).map((img, j) => (
            <li key={img.id}>
              <RefImage
                image={img}
                alt={t("collection.imageAlt", { title: c.title.ko, j: j + 1 })}
              />
            </li>
          ))}
        </ul>
        <div className="plate__body">
          <h3 className="plate__title" id={`plate-${c.id}`}>
            <Link href={href}>{c.title.ko}</Link>
          </h3>
          <div className="tag-row">
            <StrengthTag value={c.display_tier} />
            <StatusTag value={c.status} />
            {c.carried_over ? (
              <span className="tag">{t("collection.carried")}</span>
            ) : null}
            {c.ai_only ? (
              <span className="tag tag--tier-A">{t("collection.aiOnly")}</span>
            ) : null}
          </div>
          <p className="plate__meta mono">
            {t("collection.size", { n: c.size })} ·{" "}
            {t("collection.stability", { v: fmtNum(c.stability) })}
          </p>
          <dl className="attr-list">
            {c.attributes.slice(0, 4).map((a, i) => (
              <div key={`${a.id}-${a.pole}`}>
                <dt>{a.label.ko}</dt>
                <dd className="attr-list__pole">
                  {avoid ? (
                    <span>{a.pole_label.ko}</span>
                  ) : (
                    <span
                      className="mark mark--draw"
                      style={{ ["--i" as string]: index * 2 + i }}
                    >
                      {a.pole_label.ko}
                    </span>
                  )}
                </dd>
                <dd>
                  <TierTag tier={a.tier} label={a.tier_label} />
                </dd>
              </div>
            ))}
          </dl>
          <Link className="plate__more" href={href}>
            {t("collection.detail")}
            <Icon name="arrowRight" />
          </Link>
        </div>
      </div>
    </article>
  );
}

export function CollectionScreen({
  versionId,
  layout = "plates",
}: {
  versionId: string;
  layout?: "plates" | "index" | "field";
}) {
  const data = useResource(
    () =>
      unwrap(
        api.GET("/api/v1/profile-versions/{version_id}", {
          params: { path: { version_id: versionId } },
        }),
      ),
    [versionId],
  );

  if (data.status === "error") {
    return (
      <div className="wrap">
        <ErrorState error={data.error} onRetry={data.reload} />
      </div>
    );
  }
  if (data.status === "loading") {
    return (
      <div className="wrap">
        <header className="page-head">
          <h1>{t("collection.title")}</h1>
        </header>
        <Loading />
      </div>
    );
  }

  const v = data.data;
  const status = v.version.status;
  const counts = v.counts;
  return (
    <div className="wrap">
      <header className="page-head">
        <h1>{t("collection.title")}</h1>
        <div className="page-head__meta">
          <span className="mono">
            {t("collection.version", { n: v.version.number })}
          </span>
          <StatusTag value={status} />
          <span className="mono">
            {t("collection.counts", {
              ratings: counts.ratings ?? 0,
              likes: counts.likes ?? 0,
              pairs: counts.pairs ?? 0,
            })}
          </span>
        </div>
        <p className="lead">{t("collection.lead")}</p>
      </header>

      {status === "draft" ? (
        <div className="notice collection__notice">
          <Icon name="info" />
          <div className="notice__body">
            <p>{t("collection.draftNotice")}</p>
            <div className="actions">
              <Link className="btn btn--sm" href={`/p/${versionId}/review`}>
                {t("collection.review")}
              </Link>
            </div>
          </div>
        </div>
      ) : status === "rejected" ? (
        <div className="notice collection__notice">
          <Icon name="info" />
          <div className="notice__body">
            <p>{t("collection.rejectedNotice")}</p>
          </div>
        </div>
      ) : null}

      <section className="section" aria-labelledby="likes-title">
        <header className="section__row">
          <h2 id="likes-title">{t("collection.clusters")}</h2>
          <span className="mono muted">
            {t("collection.clustersCount", { n: v.clusters.length })}
          </span>
        </header>
        {v.clusters.length === 0 ? (
          <EmptyState
            title={t("collection.emptyTitle")}
            body={t("collection.emptyBody")}
            as="h3"
          >
            <Link className="btn" href="/start">
              {t("collection.rateMore")}
            </Link>
          </EmptyState>
        ) : layout === "index" ? (
          <IndexList
            clusters={v.clusters}
            versionId={versionId}
            canGuide={status === "approved"}
          />
        ) : layout === "field" ? (
          <FieldPlates
            clusters={v.clusters}
            versionId={versionId}
            canGuide={status === "approved"}
          />
        ) : (
          <div className="plates">
            {v.clusters.map((c, i) => (
              <Plate key={c.id} c={c} versionId={versionId} index={i} />
            ))}
          </div>
        )}
      </section>

      {v.avoid.length ? (
        <section className="section" aria-labelledby="avoid-title">
          <header>
            <h2 id="avoid-title">{t("collection.avoidTitle")}</h2>
            <p>{t("collection.avoidLead")}</p>
          </header>
          {layout === "index" || layout === "field" ? (
            <IndexList
              clusters={v.avoid}
              versionId={versionId}
              avoid
              canGuide={false}
            />
          ) : (
            <div className="plates plates--avoid">
              {v.avoid.map((c, i) => (
                <Plate key={c.id} c={c} versionId={versionId} index={i} avoid />
              ))}
            </div>
          )}
        </section>
      ) : null}

      {v.unclustered.length ? (
        <section className="section" aria-labelledby="loose-title">
          <header>
            <h2 id="loose-title">{t("collection.unclusteredTitle")}</h2>
            <p>{t("collection.unclusteredLead")}</p>
          </header>
          <ul className="thumbs" style={{ ["--cols" as string]: 8 }}>
            {v.unclustered.map((img, j) => (
              <li key={img.id}>
                <RefImage
                  image={img}
                  alt={t("collection.unclusteredAlt", { j: j + 1 })}
                />
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <div className="collection__foot">
        <div className="actions">
          {status === "approved" && v.clusters.length ? (
            <Link className="btn" href={`/p/${versionId}/guide`}>
              {t("collection.guide")}
              <Icon name="arrowRight" />
            </Link>
          ) : null}
          {status === "draft" ? (
            <Link className="btn" href={`/p/${versionId}/review`}>
              {t("collection.review")}
            </Link>
          ) : null}
          <Link className="btn btn--ghost" href="/start">
            {t("collection.rateMore")}
          </Link>
        </div>
        {status === "draft" ? (
          <p className="muted">{t("collection.guideLocked")}</p>
        ) : null}
      </div>
    </div>
  );
}
