"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { type ApiFailure, api, toFailure, unwrap } from "@/api/client";
import { useAppData } from "@/components/AppData";
import { Icon } from "@/components/Icon";
import { ErrorState, InlineError, Loading } from "@/components/States";
import { StatusTag } from "@/components/Tags";
import { useToast } from "@/components/Toast";
import { t, tMaybe } from "@/lib/i18n";
import { useResource } from "@/lib/useResource";

type Decision = "accept" | "reject";

export function ReviewScreen({ versionId }: { versionId: string }) {
  const router = useRouter();
  const toast = useToast();
  const { refreshMe } = useAppData();
  const data = useResource(async () => {
    const p = { params: { path: { version_id: versionId } } };
    const [version, diff] = await Promise.all([
      unwrap(api.GET("/api/v1/profile-versions/{version_id}", p)),
      unwrap(api.GET("/api/v1/profile-versions/{version_id}/diff", p)),
    ]);
    return { version, diff };
  }, [versionId]);
  const [choices, setChoices] = useState<Record<string, Decision>>({});
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiFailure | null>(null);
  const [confirmReject, setConfirmReject] = useState(false);

  const head = (lead?: string) => (
    <header className="page-head">
      <Link className="back-link" href={`/p/${versionId}`}>
        <Icon name="arrowLeft" />
        {t("review.toCollection")}
      </Link>
      <h1>{t("review.title")}</h1>
      {lead ? <p className="lead">{lead}</p> : null}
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
        {head()}
        <Loading />
      </div>
    );
  }

  const { version, diff } = data.data;
  const isDraft = diff.status === "draft";
  const decisionOf = (
    id: string,
    def: Decision,
    saved?: Decision | null,
  ): Decision => (isDraft ? (choices[id] ?? def) : (saved ?? def));
  const accepted = diff.items.filter(
    (i) => decisionOf(i.id, i.default_decision, i.decision) === "accept",
  ).length;

  const decide = async (decision: "approve" | "reject") => {
    setBusy(true);
    setErr(null);
    try {
      await unwrap(
        api.POST("/api/v1/profile-versions/{version_id}/decision", {
          params: { path: { version_id: versionId } },
          body: {
            decision,
            items:
              decision === "approve"
                ? diff.items.map((i) => ({
                    id: i.id,
                    decision: decisionOf(i.id, i.default_decision),
                  }))
                : [],
          },
        }),
      );
      await refreshMe();
      toast(
        decision === "approve" ? t("status.approved") : t("status.rejected"),
      );
      router.push(`/p/${versionId}`);
    } catch (e) {
      setErr(toFailure(e));
      setBusy(false);
    }
  };

  return (
    <div className="wrap">
      {head(t("review.lead", { n: version.version.number }))}

      {isDraft ? (
        <div className="notice review__notice">
          <Icon name="info" />
          <div className="notice__body">
            <p>
              <strong>{t("review.notice")}</strong>
            </p>
          </div>
        </div>
      ) : (
        <div className="notice review__notice">
          <Icon name="info" />
          <div className="notice__body">
            <p>
              {t("review.already")} <StatusTag value={diff.status} />
            </p>
          </div>
        </div>
      )}

      {diff.items.length === 0 ? (
        <p className="muted">{t("review.empty")}</p>
      ) : (
        <ul className="diff-list">
          {diff.items.map((i) => {
            const d = decisionOf(i.id, i.default_decision, i.decision);
            return (
              <li key={i.id} className={`diff-item diff-item--${d}`}>
                <div className="diff-item__main">
                  <span className="tag">
                    {tMaybe(`review.kind_${i.kind}`, i.kind)}
                  </span>
                  <h2 className="diff-item__title">{i.title.ko}</h2>
                  {i.strength_before || i.strength_after ? (
                    <p className="mono muted diff-item__strength">
                      {t("review.strengthChange", {
                        before: i.strength_before
                          ? tMaybe(
                              `strength.${i.strength_before}`,
                              i.strength_before,
                            )
                          : "-",
                        after: i.strength_after
                          ? tMaybe(
                              `strength.${i.strength_after}`,
                              i.strength_after,
                            )
                          : "-",
                      })}
                    </p>
                  ) : null}
                </div>
                <div
                  className="seg"
                  role="group"
                  aria-label={t("review.decisionLabel", { title: i.title.ko })}
                >
                  {(["accept", "reject"] as const).map((opt) => (
                    <button
                      key={opt}
                      type="button"
                      aria-pressed={d === opt}
                      disabled={!isDraft || busy}
                      onClick={() => setChoices((c) => ({ ...c, [i.id]: opt }))}
                    >
                      {t(`review.${opt}`)}
                    </button>
                  ))}
                </div>
              </li>
            );
          })}
        </ul>
      )}

      {isDraft ? (
        <div className="review__foot">
          <p className="mono muted">
            {t("review.summary", {
              a: accepted,
              r: diff.items.length - accepted,
            })}
          </p>
          <div className="actions">
            <button
              type="button"
              className="btn"
              onClick={() => decide("approve")}
              disabled={busy}
            >
              {busy ? t("review.working") : t("review.approve")}
            </button>
            {confirmReject ? null : (
              <button
                type="button"
                className="btn btn--ghost"
                onClick={() => setConfirmReject(true)}
                disabled={busy}
              >
                {t("review.rejectAll")}
              </button>
            )}
          </div>
          {confirmReject ? (
            <div className="confirm" role="group" aria-labelledby="reject-q">
              <strong id="reject-q">{t("review.rejectConfirm")}</strong>
              <div className="actions">
                <button
                  type="button"
                  className="btn btn--danger btn--sm"
                  onClick={() => decide("reject")}
                  disabled={busy}
                >
                  {t("review.rejectYes")}
                </button>
                <button
                  type="button"
                  className="btn btn--ghost btn--sm"
                  onClick={() => setConfirmReject(false)}
                >
                  {t("review.rejectNo")}
                </button>
              </div>
            </div>
          ) : null}
          <InlineError error={err} />
        </div>
      ) : (
        <div className="review__foot">
          <Link className="btn" href={`/p/${versionId}`}>
            {t("review.toCollection")}
          </Link>
        </div>
      )}
    </div>
  );
}
