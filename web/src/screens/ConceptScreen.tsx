"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { api, unwrap } from "@/api/client";
import { Icon } from "@/components/Icon";
import { RefImage } from "@/components/RefImage";
import { ErrorState, Loading } from "@/components/States";
import { TierTag } from "@/components/Tags";
import { t, tMaybe } from "@/lib/i18n";
import { useResource } from "@/lib/useResource";

function sourceText(s: Record<string, unknown>): {
  text: string;
  url: string | null;
} {
  const parts: string[] = [];
  for (const k of [
    "term",
    "name",
    "title",
    "label",
    "type",
    "museum",
    "source",
  ]) {
    const v = s[k];
    if (typeof v === "string" && v && !parts.includes(v)) parts.push(v);
  }
  if (typeof s.count === "number")
    parts.push(t("concept.sourceCount", { n: s.count }));
  const url =
    typeof s.url === "string"
      ? s.url
      : typeof s.uri === "string"
        ? s.uri
        : null;
  return { text: parts.join(" · ") || JSON.stringify(s), url };
}

export function ConceptScreen({ conceptId }: { conceptId: string }) {
  const router = useRouter();
  const data = useResource(
    () =>
      unwrap(
        api.GET("/api/v1/concepts/{concept_id}", {
          params: { path: { concept_id: conceptId } },
        }),
      ),
    [conceptId],
  );

  const back = (
    <button
      type="button"
      className="back-link btn--quiet"
      onClick={() => router.back()}
      style={{ border: 0, background: "none", padding: 0 }}
    >
      <Icon name="arrowLeft" />
      {t("cluster.back")}
    </button>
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
        <h1 className="sr-only">{t("state.loading")}</h1>
        <Loading />
      </div>
    );
  }
  const c = data.data;
  return (
    <div className="wrap">
      <header className="page-head">
        {back}
        <h1>{c.label.ko}</h1>
        <p className="detail__en">{c.label.en}</p>
        <div className="tag-row">
          <span className="tag">
            {tMaybe(`concept.kind_${c.kind}`, c.kind)}
          </span>
          <TierTag tier={c.tier} label={c.tier_label} />
          <span className="tag mono">{c.id}</span>
        </div>
      </header>

      <div className="concept">
        <section className="section concept__def" aria-labelledby="def-title">
          <h2 id="def-title">{t("concept.definition")}</h2>
          <p className="concept__text">{c.definition.ko}</p>
          <p className="muted concept__text-en" lang="en">
            {c.definition.en}
          </p>
          {c.poles ? (
            <dl className="concept__poles">
              {(["low", "high"] as const).map((k) =>
                c.poles?.[k] ? (
                  <div key={k}>
                    <dt>{t(`concept.${k}`)}</dt>
                    <dd>{c.poles[k].ko}</dd>
                  </div>
                ) : null,
              )}
            </dl>
          ) : null}
        </section>

        <section className="section" aria-labelledby="src-title">
          <h2 id="src-title">{t("concept.sources")}</h2>
          <ul className="plain-list">
            {c.sources.map((s, i) => {
              const { text, url } = sourceText(s);
              return (
                <li key={i}>
                  {url ? (
                    <a href={url} target="_blank" rel="noreferrer">
                      {text} <Icon name="external" />
                    </a>
                  ) : (
                    text
                  )}
                </li>
              );
            })}
            {c.aat_url ? (
              <li>
                <a href={c.aat_url} target="_blank" rel="noreferrer">
                  {t("concept.aat")} <span className="mono">{c.aat_id}</span>{" "}
                  <Icon name="external" />
                </a>
              </li>
            ) : null}
            {c.wikidata_id ? (
              <li>
                <a
                  href={`https://www.wikidata.org/wiki/${c.wikidata_id}`}
                  target="_blank"
                  rel="noreferrer"
                >
                  {t("concept.wikidata")}{" "}
                  <span className="mono">{c.wikidata_id}</span>{" "}
                  <Icon name="external" />
                </a>
              </li>
            ) : null}
          </ul>
        </section>
      </div>

      <section className="section" aria-labelledby="rel-title">
        <h2 id="rel-title">{t("concept.relations")}</h2>
        {c.relations.length === 0 ? (
          <p className="muted">{t("concept.relationsEmpty")}</p>
        ) : (
          <ul className="relation-list">
            {c.relations.map((r) => (
              <li key={r.id}>
                <span className="relation-list__type">
                  {tMaybe(`relation.${r.type}`, r.type)}
                </span>
                <span className="muted relation-list__dir">
                  {t(`concept.${r.direction}`)}
                </span>
                <span>
                  {r.other_kind ? (
                    <Link href={`/concept/${encodeURIComponent(r.other_id)}`}>
                      {r.other_label?.ko ?? r.other_id}
                    </Link>
                  ) : (
                    (r.other_label?.ko ?? r.other_id)
                  )}
                </span>
                <TierTag tier={r.tier} />
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="section" aria-labelledby="ex-title">
        <h2 id="ex-title">
          {c.examples_low?.length ? t("concept.high") : t("concept.examples")}
        </h2>
        {c.examples.length === 0 ? (
          <p className="muted">{t("concept.examplesEmpty")}</p>
        ) : (
          <ul className="thumbs" style={{ ["--cols" as string]: 6 }}>
            {c.examples.map((img, j) => (
              <li key={img.id}>
                <RefImage
                  image={img}
                  alt={t("concept.imageAlt", { label: c.label.ko, j: j + 1 })}
                />
              </li>
            ))}
          </ul>
        )}
      </section>

      {c.examples_low?.length ? (
        <section className="section" aria-labelledby="exl-title">
          <h2 id="exl-title">{t("concept.low")}</h2>
          <ul className="thumbs" style={{ ["--cols" as string]: 6 }}>
            {c.examples_low.map((img, j) => (
              <li key={img.id}>
                <RefImage
                  image={img}
                  alt={t("concept.imageAlt", { label: c.label.ko, j: j + 1 })}
                />
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}
