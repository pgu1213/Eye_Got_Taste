"use client";

import Link from "next/link";
import { createContext, type ReactNode, useContext, useEffect, useState } from "react";
import { Wordmark } from "@/components/Wordmark";
import { t } from "@/lib/i18n";

const HeaderSlot = createContext<(node: ReactNode) => void>(() => {});

/**
 * 화면이 머리줄 오른쪽에 둘 것을 정한다 (평가: 목적과 지금까지 결과, 비교: 진행 수).
 * key가 바뀔 때만 다시 그린다.
 */
export function useEvalHeader(node: ReactNode, key: string) {
  const set = useContext(HeaderSlot);
  useEffect(() => {
    set(node);
    return () => set(null);
    // node는 일부러 빼고 key가 바뀔 때만 새로 넣는다 (매번 넣으면 머리줄이 계속 다시 그려진다)
  }, [set, key]);
}

/** 평가와 비교 화면의 틀. 흰색과 회색만 쓰고 강조색을 두지 않는다. */
export function EvalShell({ children }: { children: ReactNode }) {
  const [right, setRight] = useState<ReactNode>(null);
  return (
    <div className="eval-zone" data-neutral-zone="">
      <a className="skip-link" href="#main">
        {t("nav.skip")}
      </a>
      <header className="eval-header">
        <div className="wrap eval-header__inner">
          <Link href="/" className="wordmark eval-header__mark">
            <Wordmark tone="neutral" />
          </Link>
          <div className="eval-header__right">
            {right ?? (
              <Link href="/me" className="eval-header__exit">
                {t("nav.mine")}
              </Link>
            )}
          </div>
        </div>
      </header>
      <HeaderSlot.Provider value={setRight}>
        <main id="main" tabIndex={-1}>
          {children}
        </main>
      </HeaderSlot.Provider>
    </div>
  );
}

/** 진행 줄: 몇 장째인지, 첫 결과까지 대략 몇 장인지. 언제든 그만둘 수 있다는 것을 함께 알린다. */
export function Progress({ ratings, min }: { ratings: number; min: number }) {
  const pct = Math.min(100, (ratings / Math.max(1, min)) * 100);
  const label = ratings < min ? t("rate.progressOf", { n: ratings, min }) : t("rate.progress", { n: ratings });
  return (
    <div className="progress">
      <p className="progress__text">
        <strong>{ratings}</strong>
        {ratings < min ? <span>{t("rate.progressAbout", { min })}</span> : <span>{t("rate.progressUnit")}</span>}
      </p>
      <div
        className="progress__bar"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={min}
        aria-valuenow={Math.min(ratings, min)}
        aria-label={label}
      >
        <span className="progress__fill" style={{ ["--p" as string]: (pct / 100).toFixed(4) }} />
      </div>
      <p className="progress__quit">{t("rate.anytime")}</p>
    </div>
  );
}
