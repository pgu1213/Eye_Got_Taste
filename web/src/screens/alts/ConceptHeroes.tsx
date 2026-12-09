"use client";

/*
 * 디자인 컨셉 비교용 랜딩 (베르니 요청, 2026-12-09). 컨셉마다 첫 화면의 구성이 다르다.
 * /?alt=cast&concept=plaster, /?alt=wall&concept=gallery, /?alt=sheet&concept=proof
 * 고른 컨셉만 남기고 나머지는 지운다.
 */

import { useAppData } from "@/components/AppData";
import { QuickGuide } from "@/components/StartCta";
import { t } from "@/lib/i18n";
import { Actions, Credit, KbLine, Plate, type Show, Title } from "./HomeAlts";

function Steps() {
  return <QuickGuide />;
}

function pickById(show: Show[], ids: string[], fill: number): Show[] {
  const byId = new Map(show.map((s) => [s.image.id, s]));
  const out = ids.map((i) => byId.get(i)).filter(Boolean) as Show[];
  for (const s of show) {
    if (out.length >= fill) break;
    if (!out.includes(s) && s.notes.length) out.push(s);
  }
  return out.slice(0, fill);
}

/* ---- A. 석고 아틀리에: 석고 소묘실의 선반 ------------------------------------ */
export function HomeCast() {
  const { meta } = useAppData();
  const show = meta?.showcase ?? [];
  const pieces = pickById(show, ["cleveland:149875", "aic:27318", "aic:82950", "aic:72088"], 5);
  const heights = [0.74, 0.56, 1, 0.82, 0.62];
  return (
    <div className="cast">
      <div className="wrap cast__head">
        <Title />
        <div className="cast__side">
          <p className="l-lead">{t("home.lead")}</p>
          <Actions />
        </div>
      </div>
      <section className="cast__room" aria-label="지식 베이스의 예시 이미지">
        <div className="wrap">
          <ul className="cast__shelf">
            {pieces.map((s, i) => (
              <li key={s.image.id} style={{ ["--h" as string]: heights[i] ?? 0.7 }}>
                <figure>
                  <div className="cast__piece">
                    <Plate s={s} sizes="(min-width: 1000px) 22vw, 40vw" alt={`예시 이미지 ${i + 1}`} />
                  </div>
                  <figcaption className="cast__tag">
                    <span className="mono">No. {String(i + 1).padStart(2, "0")}</span>
                    {s.notes[0] ? <span>{s.notes[0].pole_label.ko}</span> : null}
                  </figcaption>
                </figure>
              </li>
            ))}
          </ul>
        </div>
        <div className="cast__ledge" aria-hidden="true" />
      </section>
      <div className="wrap">
        <Steps />
        <KbLine />
      </div>
    </div>
  );
}

/* ---- B. 갤러리 레드 닷: 눈높이에 건 작품과 벽 라벨 -------------------------------- */
export function HomeWall() {
  const { meta } = useAppData();
  const show = (meta?.showcase ?? []).filter((s) => s.notes.length >= 2);
  const hung = show.slice(0, 5);
  const dotted = new Set([1, 3]);
  return (
    <div className="wall">
      <div className="wrap wall__head">
        <Title />
        <div className="wall__side">
          <p className="l-lead">{t("home.lead")}</p>
          <Actions />
        </div>
      </div>
      <section className="wall__hang" aria-label="지식 베이스의 예시 이미지">
        <div className="wrap">
          <ul className="wall__row">
            {hung.map((s, i) => (
              <li
                key={s.image.id}
                style={{ ["--ar" as string]: s.image.width && s.image.height ? s.image.width / s.image.height : 1 }}
              >
                <figure>
                  <div className="wall__work">
                    <Plate s={s} sizes="(min-width: 1000px) 18vw, 60vw" alt={`예시 이미지 ${i + 1}`} />
                  </div>
                  <figcaption className="wall__label">
                    <span className="wall__title">
                      {dotted.has(i) ? <span className="wall__dot" role="img" aria-label="끌림 표시" /> : null}
                      {s.notes
                        .slice(0, 2)
                        .map((n) => n.pole_label.ko)
                        .join(" · ")}
                    </span>
                    <Credit s={s} />
                  </figcaption>
                </figure>
              </li>
            ))}
          </ul>
          <p className="wall__legend">
            <span className="wall__dot" aria-hidden="true" /> 끌리는 이미지에 점을 붙이면, 점이 모인 자리가 취향이 돼요.
          </p>
        </div>
      </section>
      <div className="wrap">
        <Steps />
        <KbLine />
      </div>
    </div>
  );
}

/* ---- C. 인쇄 교정쇄: 판 위의 이미지와 명세 칸 -------------------------------- */
const SPEC: [string, string][] = [
  ["color.background", "#EEE9DF"],
  ["color.text", "#2B2A26"],
  ["color.accent", "#B8432F"],
  ["layout.measure", "64ch"],
  ["radius.base", "0px"],
  ["space.section", "96px"],
];

export function HomeSheet() {
  const { meta } = useAppData();
  const show = (meta?.showcase ?? []).filter((s) => s.notes.length >= 1);
  const plates = show.slice(0, 6);
  return (
    <div className="sheet">
      <div className="wrap sheet__head">
        <Title />
        <div className="sheet__side">
          <p className="l-lead">{t("home.lead")}</p>
          <Actions />
        </div>
      </div>
      <section className="sheet__proof" aria-label="이미지와 명세 예시">
        <div className="wrap sheet__board">
          <ul className="sheet__plates">
            {plates.map((s, i) => (
              <li key={s.image.id} className="crop">
                <Plate s={s} sizes="(min-width: 1000px) 18vw, 44vw" alt={`예시 이미지 ${i + 1}`} fit="cover" />
                <span className="sheet__no mono" aria-hidden="true">
                  p.{String(i + 1).padStart(2, "0")}
                </span>
              </li>
            ))}
          </ul>
          <div className="sheet__spec">
            <p className="sheet__spec-title">취향 명세 교정쇄</p>
            <dl>
              {SPEC.map(([k, v]) => (
                <div key={k}>
                  <dt className="mono">{k}</dt>
                  <dd className="mono">
                    {v.startsWith("#") ? (
                      <span className="swatch" style={{ background: v }} aria-hidden="true" />
                    ) : null}
                    {v}
                  </dd>
                </div>
              ))}
            </dl>
            <p className="sheet__note">값은 설명을 위한 예시예요.</p>
            <div className="sheet__bar" aria-hidden="true" />
          </div>
        </div>
      </section>
      <div className="wrap">
        <Steps />
        <KbLine />
      </div>
    </div>
  );
}
