"use client";

/*
 * S01 랜딩 대안 B (비교용, 2026-12-09 2차): 반으로 나눈 화면 (Matt Shlian, The Brand Identity 참고).
 * 왼쪽은 워드마크, 한 줄 제목, 시작 버튼, 특징 목록. 오른쪽은 화면 높이를 다 쓰는 이미지 한 장.
 * 목록에 포인터나 포커스를 두면 오른쪽 이미지가 바뀌고, 로고의 눈이 그 이미지를 본다.
 */

import { useMemo, useRef, useState } from "react";
import { useAppData } from "@/components/AppData";
import { QuickGuide, StartCta } from "@/components/StartCta";
import { Wordmark, lookAt } from "@/components/Wordmark";
import { spread } from "@/screens/HomeScreen";
import { t } from "@/lib/i18n";

export function HomeSplit() {
  const { meta } = useAppData();
  const pool = meta?.showcase;
  // 새로고침마다 다른 분야의 이미지 여섯 장
  const show = useMemo(
    () =>
      spread(
        (pool ?? []).filter((s) => s.notes.length >= 2),
        6,
      ),
    [pool],
  );
  const [cur, setCur] = useState(0);
  const stage = useRef<HTMLDivElement>(null);
  const current = show[cur];

  const pick = (i: number) => {
    setCur(i);
    lookAt(stage.current);
  };

  return (
    <>
      <section className="split" data-enter aria-labelledby="split-title">
        <div className="split__text">
          <p className="split__mark">
            <Wordmark />
          </p>
          <h1 id="split-title" className="split__title">
            {t("home.titleBefore")}
            <span className="mark mark--draw">{t("home.titleMark")}</span>
            {t("home.titleAfter")}
          </h1>
          <div className="split__cta" data-gaze="dilate">
            <StartCta />
          </div>
          {show.length ? (
            <ol className="split__index" aria-label={t("home.splitIndex")}>
              {show.map((s, i) => (
                <li key={s.image.id}>
                  <button
                    type="button"
                    aria-pressed={i === cur}
                    onPointerEnter={() => pick(i)}
                    onPointerLeave={() => lookAt(null)}
                    onFocus={() => pick(i)}
                    onBlur={() => lookAt(null)}
                    onClick={() => pick(i)}
                  >
                    <span className="mono" aria-hidden="true">
                      {String(i + 1).padStart(2, "0")}
                    </span>
                    <span className="split__label">{s.notes[0]?.pole_label.ko}</span>
                  </button>
                </li>
              ))}
            </ol>
          ) : null}
        </div>
        <div className="split__stage" ref={stage}>
          {show.map((s, i) => (
            <img
              key={s.image.id}
              className={i === cur ? "is-on" : undefined}
              src={s.image.url_960}
              srcSet={`${s.image.url_480} 480w, ${s.image.url_960} 960w`}
              sizes="(min-width: 1000px) 55vw, 100vw"
              alt={i === cur ? t("home.splitAlt") : ""}
              aria-hidden={i === cur ? undefined : true}
              width={s.image.width ?? undefined}
              height={s.image.height ?? undefined}
              decoding="async"
            />
          ))}
          {current ? (
            <ul className="split__tags" aria-label={t("home.splitTags")}>
              {current.notes.slice(0, 3).map((n) => (
                <li key={n.attribute}>
                  {n.pole_label.ko}
                  <span className={`tag tag--tier-${n.tier}`}>{n.tier_label}</span>
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      </section>
      <div className="wrap">
        <QuickGuide />
      </div>
    </>
  );
}
