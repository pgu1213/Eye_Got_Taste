"use client";

/*
 * S05 컬렉션 대안 (비교용 시안). C-A 색인, C-C 필드 가이드 도판.
 * 베르니가 하나를 고르면 CollectionScreen으로 옮기고 이 파일은 지운다.
 */

import Link from "next/link";
import type { Schemas } from "@/api/client";
import { Icon } from "@/components/Icon";
import { RefImage } from "@/components/RefImage";
import { StatusTag, StrengthTag, TierTag } from "@/components/Tags";
import { t } from "@/lib/i18n";

type Cluster = Schemas["ClusterSummary"];

const num = (i: number) => String(i + 1).padStart(2, "0");

/* ---- C-A 색인 ------------------------------------------------------- */
export function IndexList({
  clusters,
  versionId,
  avoid,
  canGuide,
}: {
  clusters: Cluster[];
  versionId: string;
  avoid?: boolean;
  canGuide: boolean;
}) {
  return (
    <ol className={`cidx${avoid ? " cidx--avoid" : ""}`}>
      {clusters.map((c, i) => {
        const href = `/p/${versionId}/c/${c.id}`;
        return (
          <li key={c.id} className="cidx__row">
            <span className="cidx__num mono" aria-hidden="true">
              {avoid ? `X${num(i)}` : num(i)}
            </span>
            <div className="cidx__head">
              <h3 className="cidx__title">
                <Link href={href}>{c.title.ko}</Link>
              </h3>
              <div className="tag-row">
                <StrengthTag value={c.display_tier} />
                <StatusTag value={c.status} />
                {c.ai_only ? (
                  <span className="tag tag--tier-A">
                    {t("collection.aiOnly")}
                  </span>
                ) : null}
              </div>
            </div>
            <p className="cidx__attrs">
              {c.attributes.slice(0, 4).map((a, j) => (
                <span key={`${a.id}-${a.pole}`}>
                  {j > 0 ? <span aria-hidden="true"> · </span> : null}
                  {a.pole_label.ko}
                </span>
              ))}
            </p>
            <ul className="cidx__imgs">
              {c.images.slice(0, 6).map((img, j) => (
                <li key={img.id}>
                  <RefImage
                    image={img}
                    alt={t("collection.imageAlt", {
                      title: c.title.ko,
                      j: j + 1,
                    })}
                    sizes="72px"
                  />
                </li>
              ))}
            </ul>
            <p className="cidx__meta mono">
              {t("collection.size", { n: c.size })}
            </p>
            <div className="cidx__go">
              {!avoid && canGuide ? (
                <Link
                  className="btn btn--sm"
                  href={`/p/${versionId}/guide?c=${c.id}`}
                >
                  가이드 만들기
                </Link>
              ) : null}
              <Link className="btn btn--ghost btn--sm" href={href}>
                자세히
              </Link>
            </div>
          </li>
        );
      })}
    </ol>
  );
}

/* ---- C-C 필드 가이드 도판 ---------------------------------------------- */
export function FieldPlates({
  clusters,
  versionId,
  canGuide,
}: {
  clusters: Cluster[];
  versionId: string;
  canGuide: boolean;
}) {
  return (
    <div className="field">
      {clusters.map((c, i) => {
        const href = `/p/${versionId}/c/${c.id}`;
        const [first, ...rest] = c.attributes.slice(0, 5);
        return (
          <article
            key={c.id}
            className={`fplate${i % 2 ? " fplate--flip" : ""}`}
            aria-labelledby={`fp-${c.id}`}
          >
            <header className="fplate__head">
              <span className="fplate__num" aria-hidden="true">
                {num(i)}
              </span>
              <div>
                <h3 className="fplate__title" id={`fp-${c.id}`}>
                  {c.title.ko}
                </h3>
                <div className="tag-row">
                  <StrengthTag value={c.display_tier} />
                  <StatusTag value={c.status} />
                  <span className="tag">
                    {t("collection.size", { n: c.size })}
                  </span>
                </div>
              </div>
            </header>
            <ul
              className="fplate__imgs"
              style={{ ["--n" as string]: Math.min(c.images.length, 6) }}
            >
              {c.images.slice(0, 6).map((img, j) => (
                <li
                  key={img.id}
                  style={{
                    ["--ar" as string]:
                      img.width && img.height ? img.width / img.height : 1,
                  }}
                >
                  <RefImage
                    image={img}
                    alt={t("collection.imageAlt", {
                      title: c.title.ko,
                      j: j + 1,
                    })}
                    sizes="(min-width: 1000px) 22vw, 45vw"
                    fit="contain"
                  />
                </li>
              ))}
            </ul>
            <div className="fplate__notes">
              {first ? (
                <p className="fplate__lead">
                  가장 자주 보인 특징은{" "}
                  <span
                    className="mark mark--draw"
                    style={{ ["--i" as string]: 0 }}
                  >
                    {first.pole_label.ko}
                  </span>{" "}
                  쪽이에요.
                </p>
              ) : null}
              <dl className="fplate__attrs">
                {[first, ...rest].filter(Boolean).map((a) =>
                  a ? (
                    <div key={`${a.id}-${a.pole}`}>
                      <dt>{a.label.ko}</dt>
                      <dd>{a.pole_label.ko}</dd>
                      <dd>
                        <TierTag tier={a.tier} label={a.tier_label} />
                      </dd>
                    </div>
                  ) : null,
                )}
              </dl>
              {c.status === "candidate" ? (
                <p className="fplate__unsure">
                  근거 이미지가 아직 적어서 후보로 두었어요. 더 평가하면 확인할
                  수 있어요.
                </p>
              ) : null}
              <div className="actions">
                {canGuide ? (
                  <Link
                    className="btn btn--sm"
                    href={`/p/${versionId}/guide?c=${c.id}`}
                  >
                    이 취향으로 가이드 만들기
                    <Icon name="arrowRight" />
                  </Link>
                ) : null}
                <Link className="btn btn--ghost btn--sm" href={href}>
                  근거 자세히
                </Link>
                <Link
                  className="btn btn--quiet btn--sm"
                  href={`/start?path=deepen&focus=${c.id}`}
                >
                  더 파고들기
                </Link>
              </div>
            </div>
          </article>
        );
      })}
    </div>
  );
}
