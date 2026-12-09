"use client";

/*
 * S01 랜딩 대안 (비교용 시안). 베르니가 하나를 고르면 HomeScreen으로 옮기고 이 파일은 지운다.
 * L-A 목차, L-B 주석 단 한 장, L-C 밀착 인화지.
 */

import Link from "next/link";
import { useState } from "react";
import type { Schemas } from "@/api/client";
import { useAppData } from "@/components/AppData";
import { Icon } from "@/components/Icon";
import { fmtDate, t } from "@/lib/i18n";

type Show = Schemas["ShowcaseItem"];

function Actions() {
  const { me } = useAppData();
  const active = me?.sessions.find(
    (s) => s.state === "active" && s.entry_path !== "transfer",
  );
  const draft = me?.profile.drafts[0];
  const approved = me?.profile.approved;
  return (
    <div className="l-actions">
      <div className="actions">
        {active ? (
          <>
            <Link className="btn" href={`/s/${active.id}/rate`}>
              {t("home.resume")}
              <Icon name="arrowRight" />
            </Link>
            <Link className="btn btn--ghost" href="/start">
              {t("home.start")}
            </Link>
          </>
        ) : (
          <Link className="btn" href="/start">
            {t("home.start")}
            <Icon name="arrowRight" />
          </Link>
        )}
      </div>
      {active ? (
        <p className="l-note mono">
          {t("home.resumeMeta", {
            n: active.ratings,
            date: fmtDate(active.updated_at),
          })}
        </p>
      ) : (
        <p className="l-note">{t("home.timeNote")}</p>
      )}
      {draft || approved ? (
        <p className="hero__links">
          {draft ? (
            <Link href={`/p/${draft.id}/review`}>{t("home.review")}</Link>
          ) : null}
          {approved ? (
            <Link href={`/p/${approved.id}`}>{t("home.collection")}</Link>
          ) : null}
        </p>
      ) : null}
    </div>
  );
}

function Title({ mark = true }: { mark?: boolean }) {
  return (
    <h1 className="l-title">
      {t("home.titleBefore")}
      {mark ? (
        <span className="mark mark--draw">{t("home.titleMark")}</span>
      ) : (
        t("home.titleMark")
      )}
      {t("home.titleAfter")}
    </h1>
  );
}

function Img({
  s,
  sizes,
  alt,
  fit = "contain",
}: {
  s: Show;
  sizes: string;
  alt: string;
  fit?: "contain" | "cover";
}) {
  const im = s.image;
  return (
    <img
      className={`l-img l-img--${fit}`}
      src={im.url_480}
      srcSet={`${im.url_480} 480w, ${im.url_960} 960w`}
      sizes={sizes}
      alt={alt}
      width={im.width ?? undefined}
      height={im.height ?? undefined}
      loading="lazy"
      decoding="async"
    />
  );
}

function Credit({ s }: { s: Show }) {
  if (!s.image.source) return null;
  return s.image.source_url ? (
    <a
      className="l-credit mono"
      href={s.image.source_url}
      target="_blank"
      rel="noreferrer"
    >
      {s.image.source}
      <Icon name="external" />
    </a>
  ) : (
    <span className="l-credit mono">{s.image.source}</span>
  );
}

function KbLine() {
  const { meta } = useAppData();
  if (!meta) return null;
  return (
    <p className="l-kb mono">
      {t("footer.kb", { version: meta.kb_version })} ·{" "}
      {t("footer.refs", { n: meta.release.references.toLocaleString("ko-KR") })}{" "}
      · 시카고 미술관, 클리블랜드 미술관 · 모두 CC0
    </p>
  );
}

/* ---- L-A 목차 ------------------------------------------------------- */
export function HomeContents() {
  const { meta } = useAppData();
  const show = meta?.showcase ?? [];
  const strip = show.slice(0, 4);
  const groupA = [show[0], show[11], show[15]].filter(Boolean) as Show[];
  const groupB = [show[1], show[5], show[10]].filter(Boolean) as Show[];
  return (
    <div className="wrap toc">
      <header className="toc__head">
        <Title />
        <p className="l-lead">{t("home.lead")}</p>
        <Actions />
      </header>
      <ol className="toc__list" aria-label="진행 순서">
        <li className="toc__row">
          <span className="toc__num" aria-hidden="true">
            01
          </span>
          <div className="toc__text">
            <h2>{t("home.step1Title")}</h2>
            <p>{t("home.step1Body")}</p>
          </div>
          <ul className="toc__fig toc__strip">
            {strip.map((s, i) => (
              <li key={s.image.id}>
                <Img s={s} sizes="160px" alt={`평가할 이미지 예 ${i + 1}`} />
              </li>
            ))}
          </ul>
        </li>
        <li className="toc__row">
          <span className="toc__num" aria-hidden="true">
            02
          </span>
          <div className="toc__text">
            <h2>{t("home.step2Title")}</h2>
            <p>{t("home.step2Body")}</p>
          </div>
          <div className="toc__fig toc__groups">
            {[groupA, groupB].map((g, gi) => (
              <figure key={gi} className="toc__group">
                <ul>
                  {g.map((s, i) => (
                    <li key={s.image.id}>
                      <Img
                        s={s}
                        sizes="120px"
                        alt={`묶음 ${gi + 1}의 이미지 ${i + 1}`}
                        fit="cover"
                      />
                    </li>
                  ))}
                </ul>
                <figcaption className="mono">
                  {gi === 0
                    ? "묶음 A · 곧은 선, 좌우 대칭"
                    : "묶음 B · 선명한 색, 평면적인"}
                </figcaption>
              </figure>
            ))}
          </div>
        </li>
        <li className="toc__row">
          <span className="toc__num" aria-hidden="true">
            03
          </span>
          <div className="toc__text">
            <h2>{t("home.step3Title")}</h2>
            <p>{t("home.step3Body")}</p>
          </div>
          <dl className="toc__fig toc__spec">
            {[
              ["color.background", "#EEE9DF"],
              ["color.text", "#2B2A26"],
              ["color.accent", "#B8432F"],
              ["layout.measure", "64ch"],
              ["radius.base", "0px"],
            ].map(([k, v]) => (
              <div key={k}>
                <dt className="mono">{k}</dt>
                <dd className="mono">
                  {v?.startsWith("#") ? (
                    <span
                      className="swatch"
                      style={{ background: v }}
                      aria-hidden="true"
                    />
                  ) : null}
                  {v}
                </dd>
              </div>
            ))}
            <p className="toc__spec-note">값은 설명을 위한 예시예요.</p>
          </dl>
        </li>
      </ol>
      <KbLine />
    </div>
  );
}

/* ---- L-B 주석 단 한 장 ------------------------------------------------ */
export function HomeAnnotated() {
  const { meta } = useAppData();
  const show = (meta?.showcase ?? []).filter((s) => s.notes.length >= 3);
  const [pick, setPick] = useState(0);
  const cur = show[pick];
  return (
    <div className="wrap anno">
      <div className="anno__text">
        <Title />
        <p className="l-lead">{t("home.lead")}</p>
        <Actions />
      </div>
      {cur ? (
        <figure className="anno__plate" aria-labelledby="anno-cap">
          <div className="anno__frame">
            <Img
              s={cur}
              sizes="(min-width: 1000px) 36vw, 92vw"
              alt="지식 베이스의 예시 이미지"
            />
          </div>
          <figcaption className="anno__notes" id="anno-cap">
            <p className="anno__label">이 이미지에서 찾은 특징</p>
            <ol>
              {cur.notes.slice(0, 4).map((n, i) => (
                <li key={n.attribute}>
                  <span className="anno__i mono">
                    {String(i + 1).padStart(2, "0")}
                  </span>
                  <span className="anno__pole">{n.pole_label.ko}</span>
                  {/* 방향 이름과 속성 이름이 거의 같으면(기하학적인, 기하학성) 한 번만 보인다 */}
                  {n.pole_label.ko.slice(0, 2) ===
                  n.attribute_label.ko.slice(0, 2) ? null : (
                    <span className="anno__attr">{n.attribute_label.ko}</span>
                  )}
                  <span className={`tag tag--tier-${n.tier}`}>
                    {n.tier_label}
                  </span>
                </li>
              ))}
            </ol>
            <p className="anno__foot">
              좋다고 한 이미지들에서 같은 특징이 되풀이되면 하나의 취향 묶음이
              돼요.
            </p>
            <Credit s={cur} />
          </figcaption>
        </figure>
      ) : null}
      {show.length > 1 ? (
        <div className="anno__pick">
          <p id="anno-pick-label" className="anno__label">
            다른 이미지로 보기
          </p>
          <ul aria-labelledby="anno-pick-label">
            {show.slice(0, 8).map((s, i) => (
              <li key={s.image.id}>
                <button
                  type="button"
                  className="anno__thumb"
                  aria-pressed={i === pick}
                  onClick={() => setPick(i)}
                  aria-label={`예시 이미지 ${i + 1}`}
                >
                  <Img s={s} sizes="96px" alt="" fit="cover" />
                </button>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <ol className="anno__steps">
        {(["step1", "step2", "step3"] as const).map((s, i) => (
          <li key={s}>
            <span className="mono">{String(i + 1).padStart(2, "0")}</span>
            <h2>{t(`home.${s}Title`)}</h2>
            <p>{t(`home.${s}Body`)}</p>
          </li>
        ))}
      </ol>
    </div>
  );
}

/* ---- L-C 밀착 인화지 -------------------------------------------------- */
export function HomeContact() {
  const { meta } = useAppData();
  const show = meta?.showcase ?? [];
  const picked = new Set([2, 9]);
  return (
    <div className="contact">
      <div className="wrap">
        <ul className="contact__sheet" aria-label="평가할 이미지 예">
          {show.slice(0, 16).map((s, i) => (
            <li
              key={s.image.id}
              className={picked.has(i) ? "is-picked" : undefined}
            >
              <Img
                s={s}
                sizes="(min-width: 1000px) 150px, 30vw"
                alt={`예시 이미지 ${i + 1}`}
                fit="cover"
              />
              <span className="contact__idx mono" aria-hidden="true">
                {String(i + 1).padStart(2, "0")}
              </span>
              {picked.has(i) ? (
                <span className="contact__score mono">+2</span>
              ) : null}
            </li>
          ))}
        </ul>
      </div>
      <div className="contact__band">
        <div className="wrap contact__band-inner">
          <Title mark={false} />
          <div className="contact__side">
            <p className="l-lead">{t("home.lead")}</p>
            <Actions />
          </div>
        </div>
      </div>
      <div className="wrap">
        <ol className="anno__steps">
          {(["step1", "step2", "step3"] as const).map((s, i) => (
            <li key={s}>
              <span className="mono">{String(i + 1).padStart(2, "0")}</span>
              <h2>{t(`home.${s}Title`)}</h2>
              <p>{t(`home.${s}Body`)}</p>
            </li>
          ))}
        </ol>
        <KbLine />
      </div>
    </div>
  );
}
