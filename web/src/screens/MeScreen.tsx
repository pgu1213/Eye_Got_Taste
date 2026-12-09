"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef, useState } from "react";
import { type ApiFailure, api, toFailure, unwrap } from "@/api/client";
import { useAppData } from "@/components/AppData";
import { Icon } from "@/components/Icon";
import { ErrorState, InlineError, Loading } from "@/components/States";
import { StatusTag } from "@/components/Tags";
import { useToast } from "@/components/Toast";
import { fmtDate, t, tMaybe } from "@/lib/i18n";
import { useResource } from "@/lib/useResource";

export function MeScreen() {
  const router = useRouter();
  const toast = useToast();
  const { refreshMe } = useAppData();
  const data = useResource(() => unwrap(api.GET("/api/v1/me")), []);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiFailure | null>(null);
  const deleteBtn = useRef<HTMLButtonElement>(null);
  const cancelBtn = useRef<HTMLButtonElement>(null);

  const head = (
    <header className="page-head">
      <h1>{t("me.title")}</h1>
    </header>
  );

  if (data.status === "error") {
    return (
      <div className="wrap">
        {head}
        <ErrorState error={data.error} onRetry={data.reload} as="h2" />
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

  const me = data.data;
  const user = me.user;
  const active = me.sessions.filter((s) => s.state !== "finished");
  const finished = me.sessions.filter(
    (s) => s.state === "finished" && s.finished_version_id,
  );
  const { approved, drafts, history } = me.profile;
  const hasAnything = !!user || me.sessions.length > 0 || history.length > 0;

  const logout = async () => {
    setBusy(true);
    try {
      await unwrap(api.POST("/api/v1/auth/logout"));
      await refreshMe();
      router.push("/");
    } catch (e) {
      setErr(toFailure(e));
      setBusy(false);
    }
  };

  const remove = async () => {
    setBusy(true);
    setErr(null);
    try {
      await unwrap(api.DELETE("/api/v1/me"));
      toast(t("me.deleted"));
      await refreshMe();
      router.push("/");
    } catch (e) {
      setErr(toFailure(e));
      setBusy(false);
    }
  };

  return (
    <div className="wrap me">
      {head}

      <section className="section" aria-labelledby="acct-title">
        <h2 id="acct-title">{t("me.account")}</h2>
        {user ? (
          <div className="stack" style={{ marginTop: 16 }}>
            <p>
              {t("me.signedIn", { email: user.email })}{" "}
              {user.role === "admin" ? (
                <span className="tag">{t("me.role_admin")}</span>
              ) : null}
            </p>
            <div className="actions">
              <button
                type="button"
                className="btn btn--ghost btn--sm"
                onClick={logout}
                disabled={busy}
              >
                {t("me.logout")}
              </button>
            </div>
          </div>
        ) : (
          <div className="stack" style={{ marginTop: 16 }}>
            <p>
              <strong>{t("me.anonTitle")}</strong>
            </p>
            <p className="muted measure">{t("me.anonBody")}</p>
            <div className="actions">
              <Link className="btn btn--sm" href="/signup">
                {t("nav.signup")}
              </Link>
              <Link className="btn btn--ghost btn--sm" href="/login">
                {t("nav.login")}
              </Link>
            </div>
          </div>
        )}
      </section>

      <section className="section" aria-labelledby="resume-title">
        <div className="section__row">
          <h2 id="resume-title">{t("me.resume")}</h2>
          <Link className="btn btn--sm" href="/start">
            {t("me.newSession")}
          </Link>
        </div>
        {active.length === 0 ? (
          <p className="muted" style={{ marginTop: 16 }}>
            {t("me.resumeEmpty")}
          </p>
        ) : (
          <ul className="me-list">
            {active.map((s) => (
              <li key={s.id}>
                <span className="me-list__main">
                  <span className="me-list__title">
                    {t("me.sessionLine", {
                      path: tMaybe(`entry.${s.entry_path}`, s.entry_path),
                      n: s.ratings,
                    })}
                  </span>
                  <span className="me-list__meta mono">
                    {fmtDate(s.updated_at)}
                  </span>
                </span>
                <Link className="btn btn--sm" href={`/s/${s.id}/rate`}>
                  {t("me.continue")}
                  <Icon name="arrowRight" />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="section" aria-labelledby="drafts-title">
        <h2 id="drafts-title">{t("me.drafts")}</h2>
        {drafts.length === 0 ? (
          <p className="muted" style={{ marginTop: 16 }}>
            {t("me.draftsEmpty")}
          </p>
        ) : (
          <ul className="me-list">
            {drafts.map((v) => (
              <li key={v.id}>
                <span className="me-list__main">
                  <span className="me-list__title">
                    {t("me.draftLine", {
                      n: v.number,
                      c: v.cluster_count,
                      date: fmtDate(v.created_at),
                    })}
                  </span>
                </span>
                <span className="actions">
                  <Link className="btn btn--ghost btn--sm" href={`/p/${v.id}`}>
                    {t("me.open")}
                  </Link>
                  <Link className="btn btn--sm" href={`/p/${v.id}/review`}>
                    {t("me.reviewGo")}
                  </Link>
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="section" aria-labelledby="approved-title">
        <h2 id="approved-title">{t("me.approved")}</h2>
        {approved ? (
          <ul className="me-list">
            <li>
              <span className="me-list__main">
                <span className="me-list__title">
                  {t("collection.version", { n: approved.number })} ·{" "}
                  {t("collection.clustersCount", { n: approved.cluster_count })}
                </span>
                <span className="me-list__meta mono">
                  {fmtDate(approved.decided_at ?? approved.created_at)}
                </span>
              </span>
              <span className="actions">
                <Link
                  className="btn btn--ghost btn--sm"
                  href={`/p/${approved.id}`}
                >
                  {t("home.collection")}
                </Link>
                <Link className="btn btn--sm" href={`/p/${approved.id}/guide`}>
                  {t("collection.guide")}
                </Link>
              </span>
            </li>
          </ul>
        ) : (
          <p className="muted measure" style={{ marginTop: 16 }}>
            {t("me.approvedEmpty")}
          </p>
        )}
      </section>

      <section className="section" aria-labelledby="history-title">
        <h2 id="history-title">{t("me.history")}</h2>
        {history.length === 0 && finished.length === 0 ? (
          <p className="muted" style={{ marginTop: 16 }}>
            {t("me.historyEmpty")}
          </p>
        ) : (
          <ul className="me-list">
            {history.map((v) => (
              <li key={v.id}>
                <span className="me-list__main">
                  <span className="me-list__title">
                    {t("collection.version", { n: v.number })}{" "}
                    <StatusTag value={v.status} />
                  </span>
                  <span className="me-list__meta mono">
                    {fmtDate(v.created_at)} ·{" "}
                    {t("collection.clustersCount", { n: v.cluster_count })}
                  </span>
                </span>
                <Link className="btn btn--ghost btn--sm" href={`/p/${v.id}`}>
                  {t("me.open")}
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>

      {hasAnything ? (
        <section className="section" aria-labelledby="delete-title">
          <div className="me__danger">
            <h2 id="delete-title">{t("me.deleteTitle")}</h2>
            <p className="muted">
              {user ? t("me.deleteBody") : t("me.deleteAnonBody")}
            </p>
            {confirming ? (
              <div className="confirm" role="group" aria-labelledby="confirm-q">
                <strong id="confirm-q">{t("me.deleteConfirm")}</strong>
                <div className="actions">
                  <button
                    type="button"
                    className="btn btn--danger btn--sm"
                    onClick={remove}
                    disabled={busy}
                  >
                    {t("me.deleteYes")}
                  </button>
                  <button
                    type="button"
                    className="btn btn--ghost btn--sm"
                    ref={cancelBtn}
                    onClick={() => {
                      setConfirming(false);
                      requestAnimationFrame(() => deleteBtn.current?.focus());
                    }}
                  >
                    {t("me.deleteNo")}
                  </button>
                </div>
              </div>
            ) : (
              <button
                type="button"
                className="btn btn--ghost btn--sm"
                ref={deleteBtn}
                onClick={() => {
                  setConfirming(true);
                  requestAnimationFrame(() => cancelBtn.current?.focus());
                }}
              >
                {t("me.delete")}
              </button>
            )}
            <InlineError error={err} />
          </div>
        </section>
      ) : null}
    </div>
  );
}
