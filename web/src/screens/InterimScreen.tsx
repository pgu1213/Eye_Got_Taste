"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { type ApiFailure, api, toFailure, unwrap } from "@/api/client";
import { Icon } from "@/components/Icon";
import { RefImage } from "@/components/RefImage";
import { EmptyState, ErrorState, InlineError, Loading } from "@/components/States";
import { TierTag } from "@/components/Tags";
import { t } from "@/lib/i18n";
import { useResource } from "@/lib/useResource";

export function InterimScreen({ sessionId }: { sessionId: string }) {
  const router = useRouter();
  const data = useResource(async () => {
    const p = { params: { path: { session_id: sessionId } } };
    const [session, interim] = await Promise.all([
      unwrap(api.GET("/api/v1/sessions/{session_id}", p)),
      unwrap(api.GET("/api/v1/sessions/{session_id}/interim", p)),
    ]);
    return { session, interim };
  }, [sessionId]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiFailure | null>(null);

  const head = (
    <header className="page-head">
      <h1>{t("interim.title")}</h1>
      {data.status === "ok" ? <p className="lead">{t("interim.lead", { likes: data.data.interim.likes })}</p> : null}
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

  const { session, interim } = data.data;
  const g = session.guidance;
  const finish = async () => {
    setBusy(true);
    setErr(null);
    try {
      const out = await unwrap(
        api.POST("/api/v1/sessions/{session_id}/finish", { params: { path: { session_id: sessionId } } }),
      );
      router.push(out.profile_version_id ? `/p/${out.profile_version_id}` : "/me");
    } catch (e) {
      setErr(toFailure(e));
      setBusy(false);
    }
  };

  const ready = g.finish_recommended || session.counts.ratings >= session.finish_min_ratings;
  const actions = (
    <div className="interim__actions">
      <div className="actions">
        {session.state === "finished" ? (
          <Link className="btn" href={session.finished_version_id ? `/p/${session.finished_version_id}` : "/me"}>
            {t("rate.toCollection")}
          </Link>
        ) : (
          <>
            {/* 마무리를 권할 만큼 모이기 전에는 '계속 평가하기'가 주 버튼이다 */}
            <Link className={`btn${ready ? " btn--ghost" : ""}`} href={`/s/${sessionId}/rate`}>
              {t("interim.continue")}
            </Link>
            <button
              type="button"
              className={`btn${ready ? "" : " btn--ghost"}`}
              onClick={finish}
              disabled={!g.finish_available || busy}
            >
              {busy ? t("rate.finishing") : t("interim.finish")}
              <Icon name="arrowRight" />
            </button>
          </>
        )}
      </div>
      {session.state !== "finished" && !g.finish_available ? (
        <p className="muted interim__locked">
          {t("interim.finishLocked", { min: session.finish_min_ratings, n: session.counts.ratings })}
        </p>
      ) : session.state !== "finished" && !ready ? (
        <p className="muted interim__locked">
          {t("interim.finishEarly", { min: session.finish_min_ratings, n: session.counts.ratings })}
        </p>
      ) : null}
      <InlineError error={err} />
    </div>
  );

  return (
    <div className="wrap">
      {head}
      {interim.groups.length === 0 ? (
        <EmptyState title={t("interim.empty")} body={t("interim.emptyBody")} />
      ) : (
        <ol className="interim__groups">
          {interim.groups.map((grp, i) => (
            <li key={grp.key} className="interim__group">
              <div className="interim__group-head">
                <h2>{t("interim.group", { i: i + 1 })}</h2>
                <span className="mono muted">{t("interim.size", { n: grp.size })}</span>
              </div>
              <ul className="thumbs" style={{ ["--cols" as string]: 4 }}>
                {grp.images.map((img, j) => (
                  <li key={img.id}>
                    <RefImage image={img} alt={t("interim.imageAlt", { i: i + 1, j: j + 1 })} />
                  </li>
                ))}
              </ul>
              <ul className="interim__attrs">
                {grp.attributes.map((a) => (
                  <li key={`${a.id}-${a.pole}`}>
                    <strong>{a.label.ko}</strong>
                    <TierTag tier={a.tier} />
                  </li>
                ))}
              </ul>
            </li>
          ))}
        </ol>
      )}
      {interim.unclustered.length ? (
        <section className="section interim__loose" aria-labelledby="loose-title">
          <header>
            <h2 id="loose-title">{t("interim.unclustered")}</h2>
            <p>{t("interim.unclusteredBody")}</p>
          </header>
          <ul className="thumbs" style={{ ["--cols" as string]: 8 }}>
            {interim.unclustered.map((img, j) => (
              <li key={img.id}>
                <RefImage image={img} alt={t("collection.unclusteredAlt", { j: j + 1 })} />
              </li>
            ))}
          </ul>
        </section>
      ) : null}
      {actions}
    </div>
  );
}
