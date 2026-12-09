"use client";

/*
 * 첫 화면의 시작 동선 (베르니 요청, 2026-12-09).
 * 승인한 프로필이 없으면 고를 것이 '처음부터 찾기 + 웹' 하나뿐이라 목적 선택 화면을 건너뛰고 바로 평가로 간다.
 * 승인한 프로필이 있으면 옮기기와 깊게 보기를 고를 수 있으니 목적 선택 화면으로 보낸다.
 */

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { api, toFailure, unwrap, type ApiFailure } from "@/api/client";
import { useAppData } from "./AppData";
import { Icon } from "./Icon";
import { InlineError } from "./States";
import { fmtDate, t } from "@/lib/i18n";

function Arrow() {
  return (
    <span className="cta__go" aria-hidden="true">
      <Icon name="arrowRight" />
    </span>
  );
}

export function StartCta({ links = true, sub = true }: { links?: boolean; sub?: boolean }) {
  const router = useRouter();
  const { me, refreshMe } = useAppData();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiFailure | null>(null);

  const active = me?.sessions.find((s) => s.state === "active" && s.entry_path !== "transfer");
  const draft = me?.profile.drafts[0];
  const approved = me?.profile.approved;

  const startNow = async () => {
    setBusy(true);
    setErr(null);
    try {
      const s = await unwrap(
        api.POST("/api/v1/sessions", {
          body: { entry_path: "new", domain: "domain.web", focus_cluster_id: null },
        }),
      );
      void refreshMe();
      router.push(`/s/${s.id}/rate`);
    } catch (x) {
      setErr(toFailure(x));
      setBusy(false);
    }
  };

  const startMain = (
    <>
      <span className="cta__text">
        <span className="cta__label">{busy ? t("start.starting") : t("home.start")}</span>
        {sub ? <span className="cta__sub">{t("home.startSub")}</span> : null}
      </span>
      <Arrow />
    </>
  );

  return (
    <div className="cta">
      {active ? (
        <>
          <Link className="cta__main" href={`/s/${active.id}/rate`}>
            <span className="cta__text">
              <span className="cta__label">{t("home.resume")}</span>
              {sub ? (
                <span className="cta__sub">
                  {t("home.resumeMeta", { n: active.ratings, date: fmtDate(active.updated_at) })}
                </span>
              ) : null}
            </span>
            <Arrow />
          </Link>
          <Link className="cta__alt" href="/start">
            {t("home.restart")}
          </Link>
        </>
      ) : approved ? (
        <Link className="cta__main" href="/start">
          <span className="cta__text">
            <span className="cta__label">{t("home.start")}</span>
            {sub ? <span className="cta__sub">{t("home.startApproved")}</span> : null}
          </span>
          <Arrow />
        </Link>
      ) : (
        <button type="button" className="cta__main" onClick={startNow} disabled={busy} aria-busy={busy}>
          {startMain}
        </button>
      )}
      <InlineError error={err} />
      {me && !me.user && !active ? <p className="cta__note">{t("home.anonShort")}</p> : null}
      {links && (draft || approved || (me && !me.user)) ? (
        <p className="cta__links">
          {draft ? <Link href={`/p/${draft.id}/review`}>{t("home.review")}</Link> : null}
          {approved ? <Link href={`/p/${approved.id}`}>{t("home.collection")}</Link> : null}
          {me && !me.user ? <Link href="/login">{t("home.login")}</Link> : null}
        </p>
      ) : null}
    </div>
  );
}

/** 첫 화면 아래의 짧은 안내. 자세한 내용은 상단 메뉴의 이용 안내로 보낸다. */
export function QuickGuide() {
  return (
    <section className="quick-guide" aria-labelledby="quick-guide-title">
      <h2 id="quick-guide-title" className="quick-guide__title">
        {t("home.stepsTitle")}
      </h2>
      <ol className="quick-guide__list">
        {(["step1", "step2", "step3"] as const).map((s, i) => (
          <li key={s}>
            <span className="quick-guide__no mono" aria-hidden="true">
              {String(i + 1).padStart(2, "0")}
            </span>
            <strong>{t(`home.${s}Title`)}</strong>
            <span>{t(`home.${s}Short`)}</span>
          </li>
        ))}
      </ol>
      <Link className="quick-guide__more" href="/how-it-works">
        {t("home.guideMore")}
        <Icon name="arrowRight" />
      </Link>
    </section>
  );
}
