"use client";

import Link from "next/link";
import {
  type CSSProperties,
  type FormEvent,
  type KeyboardEvent,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  type ApiFailure,
  api,
  type Schemas,
  toFailure,
  unwrap,
} from "@/api/client";
import { Icon } from "@/components/Icon";
import { Markdown } from "@/components/Markdown";
import { ErrorState, InlineError, Loading } from "@/components/States";
import { TierTag } from "@/components/Tags";
import { useToast } from "@/components/Toast";
import { fmtDate, t } from "@/lib/i18n";
import { useResource } from "@/lib/useResource";
import {
  GuideRequestFirst,
  GuideSpread,
  GuideTabs,
} from "@/screens/alts/GuideAlts";

type Guide = Schemas["GuideOut"];
type Validator = Schemas["ValidatorResult"];
type Target = "ai" | "designer";
type Lang = "ko" | "en";

/** 가이드 CSS에서 --egt-* 변수만 뽑아 미리보기 영역의 style로 쓴다. */
export function cssVars(css: string): Record<string, string> {
  const out: Record<string, string> = {};
  const re = /(--egt-[\w-]+)\s*:\s*([^;]+);/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(css))) {
    if (m[1] && m[2]) out[m[1]] = m[2].trim();
  }
  return out;
}

export type EvidenceRow = {
  token: string;
  type: string;
  value: string;
  rule: string | null;
  tier: string | null;
  from_taste: boolean;
  rule_status: string | null;
  references: string[];
  adjusted: boolean | null;
  attributes: {
    id: string;
    label: { ko: string };
    pole_label: { ko: string };
    tier: string;
  }[];
};

export function asRow(x: Record<string, unknown>): EvidenceRow {
  return {
    token: String(x.token ?? ""),
    type: String(x.type ?? ""),
    value: String(x.value ?? ""),
    rule: typeof x.rule === "string" ? x.rule : null,
    tier: typeof x.tier === "string" ? x.tier : null,
    from_taste: Boolean(x.from_taste),
    rule_status: typeof x.rule_status === "string" ? x.rule_status : null,
    references: Array.isArray(x.references) ? x.references.map(String) : [],
    adjusted: typeof x.adjusted === "boolean" ? x.adjusted : null,
    attributes: Array.isArray(x.attributes)
      ? (x.attributes as EvidenceRow["attributes"])
      : [],
  };
}

export function Preview({ guide }: { guide: Guide }) {
  const style = useMemo(() => cssVars(guide.css) as CSSProperties, [guide.css]);
  return (
    <div
      className="pv"
      style={style}
      role="img"
      aria-label={t("guide.previewLead")}
    >
      <div className="pv__nav" aria-hidden="true">
        <span className="pv__brand">Studio</span>
        <span className="pv__links">
          <span>{t("guide.pvNav1")}</span>
          <span>{t("guide.pvNav2")}</span>
          <span>{t("guide.pvNav3")}</span>
        </span>
      </div>
      <div className="pv__hero" aria-hidden="true">
        <p className="pv__display">{t("guide.pvTitle")}</p>
        <p className="pv__body">{t("guide.pvBody")}</p>
        <div className="pv__actions">
          <span className="pv__btn">{t("guide.pvPrimary")}</span>
          <span className="pv__btn pv__btn--ghost">
            {t("guide.pvSecondary")}
          </span>
        </div>
      </div>
      <div className="pv__grid" aria-hidden="true">
        {[0, 1].map((i) => (
          <div className="pv__card" key={i}>
            <p className="pv__heading">{t("guide.pvCardTitle")}</p>
            <p className="pv__body">{t("guide.pvCardBody")}</p>
          </div>
        ))}
      </div>
      <div className="pv__field" aria-hidden="true">
        <span className="pv__caption">{t("guide.pvInput")}</span>
        <span className="pv__input">{t("guide.pvInputPlaceholder")}</span>
        <span className="pv__caption">{t("guide.pvCaption")}</span>
      </div>
    </div>
  );
}

export function ValidationList({ items }: { items: Validator[] }) {
  return (
    <ul className="checks">
      {items.map((v) => (
        <li key={v.id} className={v.passed ? "checks__ok" : "checks__fail"}>
          <span className="checks__id mono">{v.id}</span>
          <span className="checks__name">{v.name}</span>
          <span className="checks__state">
            <Icon name={v.passed ? "check" : "close"} />
            {v.passed ? t("guide.passed") : t("guide.failed")}
          </span>
          {v.problems.length ? (
            <ul className="checks__problems">
              {v.problems.map((p, i) => (
                <li key={i}>{p}</li>
              ))}
            </ul>
          ) : null}
        </li>
      ))}
    </ul>
  );
}

export function EvidenceTable({ guide }: { guide: Guide }) {
  const rows = guide.evidence.map(asRow);
  return (
    <div
      className="table-wrap"
      tabIndex={0}
      role="region"
      aria-label={t("guide.evidence")}
    >
      <table className="table evidence-table">
        <caption className="sr-only">{t("guide.evidence")}</caption>
        <thead>
          <tr>
            <th scope="col">{t("guide.colToken")}</th>
            <th scope="col">{t("guide.colValue")}</th>
            <th scope="col">{t("guide.colBasis")}</th>
            <th scope="col">{t("guide.colTier")}</th>
            <th scope="col">{t("guide.colRefs")}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.token}>
              <th scope="row">
                <code>{r.token}</code>
              </th>
              <td className="evidence-table__value">
                {r.type === "color" ? (
                  <span
                    className="swatch"
                    style={{ background: r.value }}
                    aria-hidden="true"
                  />
                ) : null}
                <span className="mono">{r.value}</span>
              </td>
              <td>
                <span
                  className={r.from_taste ? "evidence-table__taste" : "muted"}
                >
                  {r.from_taste ? t("guide.fromTaste") : t("guide.default")}
                </span>
                {r.rule_status === "draft" ? (
                  <span className="tag evidence-table__flag">
                    {t("guide.draftRule")}
                  </span>
                ) : null}
                {r.adjusted ? (
                  <span className="evidence-table__note muted">
                    {t("guide.adjusted")}
                  </span>
                ) : null}
                {r.attributes.length ? (
                  <span className="evidence-table__attrs">
                    {r.attributes
                      .map((a) => `${a.label.ko}: ${a.pole_label.ko}`)
                      .join(", ")}
                  </span>
                ) : null}
              </td>
              <td>
                {r.tier ? (
                  <TierTag tier={r.tier} />
                ) : (
                  <span className="muted">-</span>
                )}
              </td>
              <td>
                {r.references.length ? (
                  <span className="ref-strip">
                    {r.references.slice(0, 4).map((id) => (
                      // eslint-disable-next-line @next/next/no-img-element
                      <img
                        key={id}
                        src={`/api/v1/media/${encodeURIComponent(id)}?w=480`}
                        alt={id}
                        width={28}
                        height={28}
                        loading="lazy"
                      />
                    ))}
                    <span className="mono muted">
                      {t("guide.refsCount", { n: r.references.length })}
                    </span>
                  </span>
                ) : (
                  <span className="muted">-</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Briefs({ guide }: { guide: Guide }) {
  const toast = useToast();
  const [target, setTarget] = useState<Target>("ai");
  const [lang, setLang] = useState<Lang>("ko");
  const [cache, setCache] = useState<Record<string, string>>({});
  const [err, setErr] = useState<ApiFailure | string | null>(null);
  const [copied, setCopied] = useState(false);
  const preRef = useRef<HTMLPreElement>(null);
  const key = `${target}-${lang}`;
  const text = cache[key];

  useEffect(() => {
    if (cache[key] !== undefined) return;
    let alive = true;
    setErr(null);
    unwrap(
      api.GET("/api/v1/guides/{guide_id}/brief", {
        params: { path: { guide_id: guide.id }, query: { target, lang } },
      }),
    )
      .then((b) => alive && setCache((c) => ({ ...c, [key]: b.text })))
      .catch((e: unknown) => alive && setErr(toFailure(e)));
    return () => {
      alive = false;
    };
  }, [cache, guide.id, key, lang, target]);

  useEffect(() => setCopied(false), [key]);

  const copy = async () => {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      toast(t("guide.copied"));
      setTimeout(() => setCopied(false), 2400);
    } catch {
      const el = preRef.current;
      if (el) {
        const range = document.createRange();
        range.selectNodeContents(el);
        const sel = window.getSelection();
        sel?.removeAllRanges();
        sel?.addRange(range);
      }
      setErr(t("guide.copyFailed"));
    }
  };

  const targets: Target[] = ["ai", "designer"];
  const onTabKey = (e: KeyboardEvent<HTMLButtonElement>) => {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    e.preventDefault();
    const next = target === "ai" ? "designer" : "ai";
    setTarget(next);
    document.getElementById(`brief-tab-${next}`)?.focus();
  };

  return (
    <div className="briefs">
      <div className="briefs__bar">
        <div className="tabs" role="tablist" aria-label={t("guide.briefs")}>
          {targets.map((tg) => (
            <button
              key={tg}
              id={`brief-tab-${tg}`}
              type="button"
              role="tab"
              className="tab"
              aria-selected={target === tg}
              aria-controls="brief-panel"
              tabIndex={target === tg ? 0 : -1}
              onClick={() => setTarget(tg)}
              onKeyDown={onTabKey}
            >
              {tg === "ai" ? t("guide.targetAi") : t("guide.targetDesigner")}
            </button>
          ))}
        </div>
        <div
          className="seg"
          role="group"
          aria-label={t("guide.langKo") + " / " + t("guide.langEn")}
        >
          {(["ko", "en"] as const).map((l) => (
            <button
              key={l}
              type="button"
              aria-pressed={lang === l}
              onClick={() => setLang(l)}
            >
              {l === "ko" ? t("guide.langKo") : t("guide.langEn")}
            </button>
          ))}
        </div>
      </div>
      <div
        id="brief-panel"
        role="tabpanel"
        aria-labelledby={`brief-tab-${target}`}
        className="briefs__panel"
      >
        {text === undefined && !err ? <Loading /> : null}
        {text !== undefined ? (
          <>
            <div className="briefs__tools">
              <button
                type="button"
                className="btn btn--sm"
                onClick={copy}
                data-testid="copy-brief"
              >
                <Icon name={copied ? "check" : "copy"} />
                {copied ? t("guide.copied") : t("guide.copy")}
              </button>
            </div>
            <pre className="brief" ref={preRef} lang={lang} tabIndex={0}>
              {text}
            </pre>
          </>
        ) : null}
        <InlineError error={err} />
      </div>
    </div>
  );
}

function GuideView({
  guide,
  titleOf,
}: {
  guide: Guide;
  titleOf: (id: string | null) => string;
}) {
  return (
    <div className="guide-view">
      <header className="guide-view__head">
        <h2>
          {titleOf(guide.primary_cluster_id)}
          {guide.secondary_cluster_id ? (
            <span className="muted">
              {" "}
              + {titleOf(guide.secondary_cluster_id)}
            </span>
          ) : null}
        </h2>
        <p className="mono muted guide-view__meta">
          {t("guide.kb", { v: guide.kb_version })} ·{" "}
          {t("guide.hash", { hash: guide.content_hash.slice(0, 12) })} ·{" "}
          {fmtDate(guide.created_at)}
        </p>
      </header>

      <section className="section guide-preview" aria-labelledby="pv-title">
        <header>
          <h2 id="pv-title">{t("guide.preview")}</h2>
          <p>{t("guide.previewLead")}</p>
        </header>
        <Preview guide={guide} />
      </section>

      <section className="section" aria-labelledby="val-title">
        <header>
          <h2 id="val-title">{t("guide.validation")}</h2>
          <p>{t("guide.validationLead")}</p>
        </header>
        <ValidationList items={guide.validation} />
      </section>

      <section className="section" aria-labelledby="ev-title">
        <header>
          <h2 id="ev-title">{t("guide.evidence")}</h2>
          <p>{t("guide.evidenceLead")}</p>
        </header>
        <EvidenceTable guide={guide} />
      </section>

      <section className="section" aria-labelledby="brief-title">
        <header>
          <h2 id="brief-title">{t("guide.briefs")}</h2>
          <p>{t("guide.briefsLead")}</p>
        </header>
        <Briefs guide={guide} key={guide.id} />
      </section>

      <section className="section" aria-labelledby="dl-title">
        <h2 id="dl-title">{t("guide.downloads")}</h2>
        <div className="actions" style={{ marginTop: 16 }}>
          <a
            className="btn btn--ghost"
            href={`/api/v1/guides/${guide.id}/tokens?format=dtcg`}
            download
          >
            <Icon name="download" />
            {t("guide.dtcg")}
          </a>
          <a
            className="btn btn--ghost"
            href={`/api/v1/guides/${guide.id}/tokens?format=css`}
            download
          >
            <Icon name="download" />
            {t("guide.css")}
          </a>
        </div>
      </section>

      <section className="section" aria-labelledby="full-title">
        <details className="guide-full">
          <summary>
            <h2 id="full-title">{t("guide.full")}</h2>
          </summary>
          <Markdown source={guide.guide_md} />
        </details>
      </section>
    </div>
  );
}

export function GuideScreen({
  versionId,
  layout = "long",
}: {
  versionId: string;
  layout?: "long" | "tabs" | "spread" | "request";
}) {
  const toast = useToast();
  const data = useResource(async () => {
    const p = { params: { path: { version_id: versionId } } };
    const [version, guides] = await Promise.all([
      unwrap(api.GET("/api/v1/profile-versions/{version_id}", p)),
      unwrap(api.GET("/api/v1/profile-versions/{version_id}/guides", p)),
    ]);
    return { version, guides };
  }, [versionId]);
  const [primary, setPrimary] = useState<string | null>(null);
  const [secondaryPick, setSecondary] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiFailure | null>(null);
  const [blocked, setBlocked] = useState<Validator[] | null>(null);
  // 컬렉션의 '가이드 만들기'에서 온 묶음(?c=)
  const [wanted, setWanted] = useState<string | null>(null);

  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    const g = q.get("g");
    const c = q.get("c");
    if (g) setSelected(g);
    else if (c) setWanted(c);
  }, []);

  const head = (
    <header className="page-head">
      <Link className="back-link" href={`/p/${versionId}`}>
        <Icon name="arrowLeft" />
        {t("cluster.back")}
      </Link>
      <h1>{t("guide.title")}</h1>
      <p className="lead">{t("guide.lead")}</p>
    </header>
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
        {head}
        <Loading />
      </div>
    );
  }

  const { version, guides } = data.data;
  const likes = version.clusters;
  const approved = version.version.status === "approved";
  const titleOf = (id: string | null) =>
    likes.find((c) => c.id === id)?.title.ko ?? "";
  const want = wanted && likes.some((c) => c.id === wanted) ? wanted : null;
  // 묶음을 정해서 왔으면 그 묶음이 주 묶음인 가이드를 보여 주고, 없으면 만들기 양식을 그 묶음으로 채워 둔다
  const current =
    guides.find((g) => g.id === selected) ??
    (want
      ? (guides.find(
          (g) => g.primary_cluster_id === want && !g.secondary_cluster_id,
        ) ??
        guides.find((g) => g.primary_cluster_id === want) ??
        null)
      : (guides[0] ?? null));
  // 고르기 전에는 지금 보고 있는 가이드의 조합을 보여 준다
  const prim =
    primary ?? want ?? current?.primary_cluster_id ?? likes[0]?.id ?? null;
  const secondary =
    secondaryPick ??
    (primary === null ? (current?.secondary_cluster_id ?? "") : "");

  const create = async (e: FormEvent) => {
    e.preventDefault();
    if (!prim) return;
    setBusy(true);
    setErr(null);
    setBlocked(null);
    try {
      const g = await unwrap(
        api.POST("/api/v1/guides", {
          body: {
            profile_version_id: versionId,
            domain: "domain.web",
            primary_cluster_id: prim,
            secondary_cluster_id: secondary || null,
          },
        }),
      );
      data.set({
        version,
        guides: [g, ...guides.filter((x) => x.id !== g.id)],
      });
      setSelected(g.id);
      window.history.replaceState(null, "", `?g=${g.id}`);
      toast(t("guide.made"));
    } catch (x) {
      const f = toFailure(x);
      const detail = f.detail as { validation?: Validator[] } | undefined;
      if (f.code === "validation_failed" && detail?.validation)
        setBlocked(detail.validation);
      else setErr(f);
    } finally {
      setBusy(false);
    }
  };

  const compact = layout !== "long";
  const form = (
    <form className="guide-form" onSubmit={create}>
      <fieldset className="start__group">
        <legend>{t("guide.primary")}</legend>
        <ul className="choice-list">
          {likes.map((c) => (
            <li key={c.id}>
              <label className="choice">
                <input
                  type="radio"
                  name="primary"
                  value={c.id}
                  checked={prim === c.id}
                  onChange={() => {
                    setPrimary(c.id);
                    if (secondary === c.id) setSecondary("");
                  }}
                />
                <span>
                  <span className="choice__title">{c.title.ko}</span>
                  <span className="choice__body" style={{ display: "block" }}>
                    {t("collection.size", { n: c.size })} ·{" "}
                    {t("collection.strengthLabel")}{" "}
                    {t(`strength.${c.display_tier}`)}
                  </span>
                </span>
              </label>
            </li>
          ))}
        </ul>
      </fieldset>
      <fieldset className="start__group">
        <legend>{t("guide.secondary")}</legend>
        <ul className="choice-list">
          <li>
            <label className="choice">
              <input
                type="radio"
                name="secondary"
                value=""
                checked={secondary === ""}
                onChange={() => setSecondary("")}
              />
              <span className="choice__title">{t("guide.secondaryNone")}</span>
            </label>
          </li>
          {likes
            .filter((c) => c.id !== prim)
            .map((c) => (
              <li key={c.id}>
                <label className="choice">
                  <input
                    type="radio"
                    name="secondary"
                    value={c.id}
                    checked={secondary === c.id}
                    onChange={() => setSecondary(c.id)}
                  />
                  <span className="choice__title">{c.title.ko}</span>
                </label>
              </li>
            ))}
        </ul>
      </fieldset>
      <div className="guide-form__submit">
        <button type="submit" className="btn" disabled={busy || !prim}>
          {busy ? t("guide.creating") : t("guide.create")}
        </button>
        <InlineError error={err} />
      </div>
    </form>
  );

  return (
    <div className="wrap">
      {head}

      {!approved ? (
        <div className="notice">
          <Icon name="info" />
          <div className="notice__body">
            <p>{t("guide.notApproved")}</p>
            <div className="actions">
              <Link className="btn btn--sm" href={`/p/${versionId}/review`}>
                {t("guide.toReview")}
              </Link>
            </div>
          </div>
        </div>
      ) : likes.length === 0 ? (
        <div className="notice">
          <Icon name="info" />
          <div className="notice__body">
            <p>{t("guide.noClusters")}</p>
          </div>
        </div>
      ) : compact && current ? (
        <details className="gx-change">
          <summary>묶음 바꿔서 다시 만들기</summary>
          {form}
        </details>
      ) : (
        form
      )}

      {blocked ? (
        <div className="notice notice--error guide-blocked" role="alert">
          <Icon name="alert" />
          <div className="notice__body">
            <strong>{t("guide.blocked")}</strong>
            <p>{t("guide.blockedBody")}</p>
            <ValidationList items={blocked} />
          </div>
        </div>
      ) : null}

      {guides.length > 1 && !compact ? (
        <section className="section" aria-labelledby="prev-title">
          <h2 id="prev-title">{t("guide.previous")}</h2>
          <ul className="prev-guides">
            {guides.map((g) => (
              <li key={g.id}>
                <span>
                  {titleOf(g.primary_cluster_id)}
                  {g.secondary_cluster_id
                    ? ` + ${titleOf(g.secondary_cluster_id)}`
                    : ""}
                  <span className="mono muted"> · {fmtDate(g.created_at)}</span>
                </span>
                <button
                  type="button"
                  className="btn btn--ghost btn--sm"
                  aria-pressed={current?.id === g.id}
                  onClick={() => {
                    setSelected(g.id);
                    window.history.replaceState(null, "", `?g=${g.id}`);
                  }}
                >
                  {t("guide.open")}
                </button>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      {current ? (
        layout === "tabs" ? (
          <GuideTabs guide={current} titleOf={titleOf} key={current.id} />
        ) : layout === "spread" ? (
          <GuideSpread guide={current} titleOf={titleOf} key={current.id} />
        ) : layout === "request" ? (
          <GuideRequestFirst
            guide={current}
            titleOf={titleOf}
            key={current.id}
          />
        ) : (
          <GuideView guide={current} titleOf={titleOf} key={current.id} />
        )
      ) : null}
    </div>
  );
}
