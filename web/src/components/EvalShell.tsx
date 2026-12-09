"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import { t } from "@/lib/i18n";

/** 평가와 비교 화면의 틀. 흰색과 회색만 쓰고 강조색을 두지 않는다. */
export function EvalShell({ children }: { children: ReactNode }) {
  return (
    <div className="eval-zone" data-neutral-zone="">
      <a className="skip-link" href="#main">
        {t("nav.skip")}
      </a>
      <header className="eval-header">
        <div className="wrap eval-header__inner">
          <Link href="/" className="wordmark" aria-label="eye got taste. 처음으로">
            eye got taste.
          </Link>
          <Link href="/me" className="eval-header__exit">
            {t("nav.mine")}
          </Link>
        </div>
      </header>
      <main id="main" tabIndex={-1}>
        {children}
      </main>
    </div>
  );
}

export function Progress({
  ratings,
  min,
  limit,
}: {
  ratings: number;
  min: number;
  limit: number;
}) {
  const pct = Math.min(100, (ratings / Math.max(1, limit)) * 100);
  const minPct = Math.min(100, (min / Math.max(1, limit)) * 100);
  return (
    <div className="progress">
      <p className="progress__text">
        <strong className="mono">{t("rate.progress", { n: ratings })}</strong>
        <span>{ratings >= min ? t("rate.progressReady") : t("rate.progressMin", { min })}</span>
        <span className="progress__max mono">{t("rate.progressMax", { limit })}</span>
      </p>
      <div
        className="progress__bar"
        role="progressbar"
        aria-valuemin={0}
        aria-valuemax={limit}
        aria-valuenow={ratings}
        aria-label={t("rate.progress", { n: ratings })}
      >
        <span className="progress__fill" style={{ width: `${pct}%` }} />
        <span className="progress__min" style={{ left: `${minPct}%` }} aria-hidden="true" />
      </div>
    </div>
  );
}
