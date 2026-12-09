"use client";

/*
 * S07 가이드 대안 (비교용 시안). G-A 탭, G-B 명세서 펼침면, G-C 요청서 먼저.
 * 베르니가 하나를 고르면 GuideScreen으로 옮기고 이 파일은 지운다.
 */

import { type KeyboardEvent, useState } from "react";
import { api, type Schemas, unwrap } from "@/api/client";
import { Icon } from "@/components/Icon";
import { Markdown } from "@/components/Markdown";
import { TierTag } from "@/components/Tags";
import { useToast } from "@/components/Toast";
import { fmtDate, t } from "@/lib/i18n";
import {
  asRow,
  Briefs,
  EvidenceTable,
  Preview,
  ValidationList,
} from "@/screens/GuideScreen";

type Guide = Schemas["GuideOut"];
type TitleOf = (id: string | null) => string;

const ROLE: Record<string, string> = {
  "color.background": "바탕",
  "color.surface": "면",
  "color.text": "글자",
  "color.text-muted": "보조 글자",
  "color.border": "선",
  "color.accent": "강조",
  "color.on-accent": "강조 위 글자",
};

function Head({ guide, titleOf }: { guide: Guide; titleOf: TitleOf }) {
  const passed = guide.validation.every((v) => v.passed);
  return (
    <header className="gx-head">
      <div className="gx-head__text">
        <h2 className="gx-head__title">
          {titleOf(guide.primary_cluster_id)}
          {guide.secondary_cluster_id ? (
            <span className="gx-head__plus">
              {" "}
              + {titleOf(guide.secondary_cluster_id)}
            </span>
          ) : null}
        </h2>
        <p className="gx-head__meta mono">
          웹·앱 · {t("guide.kb", { v: guide.kb_version })} ·{" "}
          {fmtDate(guide.created_at)} ·{" "}
          {passed ? "검증 6개 통과" : "검증 실패 있음"}
        </p>
      </div>
      <div className="gx-head__actions">
        <CopyBrief guide={guide} />
        <a
          className="btn btn--ghost"
          href={`/api/v1/guides/${guide.id}/tokens?format=css`}
          download
        >
          <Icon name="download" />
          {t("guide.css")}
        </a>
      </div>
    </header>
  );
}

/** 머리의 '요청서 복사': AI용 한국어 요청서를 바로 복사한다. */
function CopyBrief({ guide }: { guide: Guide }) {
  const toast = useToast();
  const [done, setDone] = useState(false);
  const copy = async () => {
    try {
      const b = await unwrap(
        api.GET("/api/v1/guides/{guide_id}/brief", {
          params: {
            path: { guide_id: guide.id },
            query: { target: "ai", lang: "ko" },
          },
        }),
      );
      await navigator.clipboard.writeText(b.text);
      setDone(true);
      toast(t("guide.copied"));
      setTimeout(() => setDone(false), 2400);
    } catch {
      toast(t("guide.copyFailed"));
    }
  };
  return (
    <button type="button" className="btn" onClick={copy}>
      <Icon name={done ? "check" : "copy"} />
      {done ? t("guide.copied") : "요청서 복사"}
    </button>
  );
}

/** PRD 시안의 가이드 요약: 팔레트, 글자, 배치, 근거 이미지. */
function Summary({ guide }: { guide: Guide }) {
  const rows = guide.evidence.map(asRow);
  const colors = rows.filter((r) => r.type === "color");
  const pick = (k: string) => rows.find((r) => r.token === k)?.value ?? "-";
  const refs = [...new Set(rows.flatMap((r) => r.references))].slice(0, 8);
  const attrs = [
    ...new Map(
      rows.flatMap((r) => r.attributes).map((a) => [`${a.id}`, a] as const),
    ).values(),
  ].slice(0, 6);
  return (
    <div className="gx-sum">
      <section className="gx-sum__block" aria-labelledby="sum-color">
        <h3 id="sum-color">색</h3>
        <ul className="gx-swatches">
          {colors.map((c) => (
            <li key={c.token}>
              <span
                className="gx-swatch"
                style={{ background: c.value }}
                aria-hidden="true"
              />
              <span className="mono">{c.value}</span>
              <span className="gx-swatch__role">
                {ROLE[c.token] ?? c.token}
              </span>
            </li>
          ))}
        </ul>
      </section>
      <section className="gx-sum__block" aria-labelledby="sum-type">
        <h3 id="sum-type">글자</h3>
        <dl className="gx-kv">
          <div>
            <dt>제목</dt>
            <dd>
              {pick("font.family-display").split(",")[0]} ·{" "}
              {pick("type.display")}
            </dd>
          </div>
          <div>
            <dt>본문</dt>
            <dd>
              {pick("font.family-body").split(",")[0]} · {pick("type.body")}
            </dd>
          </div>
          <div>
            <dt>캡션</dt>
            <dd>{pick("type.caption")}</dd>
          </div>
        </dl>
      </section>
      <section className="gx-sum__block" aria-labelledby="sum-layout">
        <h3 id="sum-layout">배치와 형태</h3>
        <dl className="gx-kv">
          <div>
            <dt>한 줄 길이</dt>
            <dd>{pick("layout.measure")}</dd>
          </div>
          <div>
            <dt>단 수</dt>
            <dd>{pick("layout.columns")}</dd>
          </div>
          <div>
            <dt>구획 간격</dt>
            <dd>{pick("space.section")}</dd>
          </div>
          <div>
            <dt>모서리</dt>
            <dd>{pick("radius.base")}</dd>
          </div>
        </dl>
      </section>
      {attrs.length ? (
        <section className="gx-sum__block" aria-labelledby="sum-attr">
          <h3 id="sum-attr">이 가이드가 따른 취향 특징</h3>
          <ul className="gx-attrs">
            {attrs.map((a) => (
              <li key={a.id}>
                {a.pole_label.ko} <TierTag tier={a.tier} />
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {refs.length ? (
        <section className="gx-sum__block" aria-labelledby="sum-refs">
          <h3 id="sum-refs">근거 이미지</h3>
          <ul className="gx-refs">
            {refs.map((id) => (
              <li key={id}>
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={`/api/v1/media/${encodeURIComponent(id)}?w=480`}
                  alt={id}
                  loading="lazy"
                />
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}

function Downloads({ guide }: { guide: Guide }) {
  return (
    <div className="actions">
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
  );
}

/* ---- G-A 탭 --------------------------------------------------------- */
const TABS = [
  ["sum", "요약"],
  ["pv", "미리보기"],
  ["brief", "요청서"],
  ["ev", "토큰별 근거"],
  ["val", "검증"],
] as const;
type Tab = (typeof TABS)[number][0];

export function GuideTabs({
  guide,
  titleOf,
}: {
  guide: Guide;
  titleOf: TitleOf;
}) {
  const [tab, setTab] = useState<Tab>("sum");
  const onKey = (e: KeyboardEvent<HTMLButtonElement>) => {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    e.preventDefault();
    const i = TABS.findIndex(([k]) => k === tab);
    const n =
      TABS[
        (i + (e.key === "ArrowRight" ? 1 : TABS.length - 1)) % TABS.length
      ]?.[0] ?? "sum";
    setTab(n);
    document.getElementById(`gx-tab-${n}`)?.focus();
  };
  return (
    <div className="gx gx--tabs">
      <Head guide={guide} titleOf={titleOf} />
      <div className="tabs gx-tabs" role="tablist" aria-label="가이드 내용">
        {TABS.map(([k, label]) => (
          <button
            key={k}
            id={`gx-tab-${k}`}
            type="button"
            role="tab"
            className="tab"
            aria-selected={tab === k}
            aria-controls="gx-panel"
            tabIndex={tab === k ? 0 : -1}
            onClick={() => setTab(k)}
            onKeyDown={onKey}
          >
            {label}
          </button>
        ))}
      </div>
      <div
        id="gx-panel"
        role="tabpanel"
        aria-labelledby={`gx-tab-${tab}`}
        className="gx-panel"
      >
        {tab === "sum" ? <Summary guide={guide} /> : null}
        {tab === "pv" ? <Preview guide={guide} /> : null}
        {tab === "brief" ? <Briefs guide={guide} /> : null}
        {tab === "ev" ? <EvidenceTable guide={guide} /> : null}
        {tab === "val" ? <ValidationList items={guide.validation} /> : null}
      </div>
    </div>
  );
}

/* ---- G-B 명세서 펼침면 ------------------------------------------------- */
export function GuideSpread({
  guide,
  titleOf,
}: {
  guide: Guide;
  titleOf: TitleOf;
}) {
  return (
    <div className="gx gx--spread">
      <Head guide={guide} titleOf={titleOf} />
      <div className="gx-spread">
        <div className="gx-spread__left">
          <Preview guide={guide} />
          <p className="gx-note">{t("guide.previewLead")}</p>
        </div>
        <div className="gx-spread__right">
          <Summary guide={guide} />
          <section className="gx-sec" aria-labelledby="sp-val">
            <h3 id="sp-val">{t("guide.validation")}</h3>
            <ValidationList items={guide.validation} />
          </section>
        </div>
      </div>
      <section className="section" aria-labelledby="sp-brief">
        <h2 id="sp-brief">{t("guide.briefs")}</h2>
        <Briefs guide={guide} />
      </section>
      <section className="section" aria-labelledby="sp-ev">
        <details className="guide-full">
          <summary>
            <h2 id="sp-ev">{t("guide.evidence")}</h2>
          </summary>
          <EvidenceTable guide={guide} />
        </details>
      </section>
      <section className="section">
        <Downloads guide={guide} />
      </section>
    </div>
  );
}

/* ---- G-C 요청서 먼저 ---------------------------------------------------- */
export function GuideRequestFirst({
  guide,
  titleOf,
}: {
  guide: Guide;
  titleOf: TitleOf;
}) {
  return (
    <div className="gx gx--request">
      <header className="gx-head gx-head--plain">
        <div className="gx-head__text">
          <h2 className="gx-head__title">
            {titleOf(guide.primary_cluster_id)}
            {guide.secondary_cluster_id ? (
              <span className="gx-head__plus">
                {" "}
                + {titleOf(guide.secondary_cluster_id)}
              </span>
            ) : null}
          </h2>
          <p className="gx-head__meta mono">
            웹·앱 · {t("guide.kb", { v: guide.kb_version })} ·{" "}
            {fmtDate(guide.created_at)}
          </p>
        </div>
      </header>
      <div className="gx-request">
        <Briefs guide={guide} />
      </div>
      <section className="section" aria-labelledby="rq-why">
        <h2 id="rq-why">이 요청서가 나온 근거</h2>
        <div className="gx-why">
          <Summary guide={guide} />
          <div>
            <Preview guide={guide} />
            <p className="gx-note">{t("guide.previewLead")}</p>
          </div>
        </div>
      </section>
      <section className="section" aria-labelledby="rq-val">
        <h2 id="rq-val">{t("guide.validation")}</h2>
        <ValidationList items={guide.validation} />
      </section>
      <section className="section" aria-labelledby="rq-ev">
        <details className="guide-full">
          <summary>
            <h2 id="rq-ev">{t("guide.evidence")}</h2>
          </summary>
          <EvidenceTable guide={guide} />
        </details>
      </section>
      <section className="section">
        <h2>{t("guide.downloads")}</h2>
        <div style={{ marginTop: 16 }}>
          <Downloads guide={guide} />
        </div>
      </section>
      <section className="section">
        <details className="guide-full">
          <summary>
            <h2>{t("guide.full")}</h2>
          </summary>
          <Markdown source={guide.guide_md} />
        </details>
      </section>
    </div>
  );
}
