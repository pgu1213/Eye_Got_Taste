"use client";

import Link from "next/link";
import { t } from "@/lib/i18n";

export default function ErrorPage({
  reset,
}: {
  error: Error;
  reset: () => void;
}) {
  return (
    <main id="main" className="wrap">
      <div className="state">
        <h1>{t("state.errorTitle")}</h1>
        <p>{t("state.errorBody")}</p>
        <div className="actions">
          <button type="button" className="btn" onClick={reset}>
            {t("state.retry")}
          </button>
          <Link className="btn btn--ghost" href="/">
            {t("state.goHome")}
          </Link>
        </div>
      </div>
    </main>
  );
}
