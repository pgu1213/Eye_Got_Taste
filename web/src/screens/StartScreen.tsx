"use client";

import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";
import {
  api,
  type Schemas,
  toFailure,
  unwrap,
  type ApiFailure,
} from "@/api/client";
import { useAppData } from "@/components/AppData";
import { Icon } from "@/components/Icon";
import { ErrorState, InlineError, Loading } from "@/components/States";
import { t } from "@/lib/i18n";
import { useResource } from "@/lib/useResource";

type Path = "new" | "transfer" | "deepen";

export function StartScreen({
  initialPath = "new",
  initialFocus = null,
}: {
  initialPath?: Path;
  initialFocus?: string | null;
} = {}) {
  const router = useRouter();
  const { meta, refreshMe } = useAppData();
  const data = useResource(async () => {
    const current = await unwrap(api.GET("/api/v1/profiles/current"));
    let version: Schemas["VersionOut"] | null = null;
    if (current.approved) {
      version = await unwrap(
        api.GET("/api/v1/profile-versions/{version_id}", {
          params: { path: { version_id: current.approved.id } },
        }),
      );
    }
    return { current, version };
  }, []);
  const [pathPick, setPath] = useState<Path>(initialPath);
  const [domain, setDomain] = useState("domain.web");
  const [focus, setFocus] = useState<string | null>(initialFocus);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<ApiFailure | null>(null);

  if (data.status === "error") {
    return (
      <div className="wrap">
        <ErrorState error={data.error} onRetry={data.reload} />
      </div>
    );
  }
  if (data.status === "loading" || !meta) {
    return (
      <div className="wrap">
        <header className="page-head">
          <h1>{t("start.title")}</h1>
        </header>
        <Loading />
      </div>
    );
  }

  const approved = data.data.current.approved;
  const likes = data.data.version?.clusters ?? [];
  // 컬렉션의 '더 파고들기'에서 온 경우 그 묶음을 미리 고른다. 승인본이 없거나 묶음이 없으면 기본값으로 돌아간다
  const path: Path = pathPick !== "new" && !approved ? "new" : pathPick;
  const focusId =
    (focus && likes.some((c) => c.id === focus) ? focus : null) ??
    likes[0]?.id ??
    null;

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    try {
      const s = await unwrap(
        api.POST("/api/v1/sessions", {
          body: {
            entry_path: path,
            domain,
            focus_cluster_id: path === "deepen" ? focusId : null,
          },
        }),
      );
      void refreshMe();
      if (path === "transfer" && s.finished_version_id) {
        router.push(`/p/${s.finished_version_id}/guide`);
      } else {
        router.push(`/s/${s.id}/rate`);
      }
    } catch (x) {
      setErr(toFailure(x));
      setBusy(false);
    }
  };

  const paths: { id: Path; body: string; needs: boolean }[] = [
    { id: "new", body: t("start.newBody"), needs: false },
    { id: "transfer", body: t("start.transferBody"), needs: true },
    { id: "deepen", body: t("start.deepenBody"), needs: true },
  ];

  const submitLabel =
    path === "transfer"
      ? t("start.submitTransfer")
      : path === "deepen"
        ? t("start.submitDeepen")
        : t("start.submitNew");
  const canSubmit = !busy && (path !== "deepen" || !!focusId);

  return (
    <div className="wrap">
      <header className="page-head">
        <h1>{t("start.title")}</h1>
        <p className="lead">{t("start.lead")}</p>
      </header>
      <form className="start" onSubmit={onSubmit}>
        <fieldset className="start__group">
          <legend>{t("start.pathLegend")}</legend>
          <ul className="choice-list">
            {paths.map((p) => {
              const disabled = p.needs && !approved;
              return (
                <li key={p.id}>
                  <label
                    className={`choice${disabled ? " choice--disabled" : ""}`}
                  >
                    <input
                      type="radio"
                      name="path"
                      value={p.id}
                      checked={path === p.id}
                      disabled={disabled}
                      aria-describedby={`path-${p.id}-body${disabled ? ` path-${p.id}-why` : ""}`}
                      onChange={() => setPath(p.id)}
                    />
                    <span>
                      <span className="choice__title">
                        {t(`entry.${p.id}`)}
                      </span>
                      <span
                        className="choice__body"
                        id={`path-${p.id}-body`}
                        style={{ display: "block" }}
                      >
                        {p.body}
                      </span>
                      {disabled ? (
                        <span
                          className="choice__why"
                          id={`path-${p.id}-why`}
                          style={{ display: "block" }}
                        >
                          {t("start.needsApproved")}
                        </span>
                      ) : null}
                    </span>
                  </label>
                </li>
              );
            })}
          </ul>
        </fieldset>

        {path === "deepen" ? (
          <fieldset className="start__group">
            <legend>{t("start.focusLegend")}</legend>
            {likes.length === 0 ? (
              <p className="muted">{t("start.focusEmpty")}</p>
            ) : (
              <ul className="choice-list">
                {likes.map((c) => (
                  <li key={c.id}>
                    <label className="choice">
                      <input
                        type="radio"
                        name="focus"
                        value={c.id}
                        checked={focusId === c.id}
                        onChange={() => setFocus(c.id)}
                      />
                      <span>
                        <span className="choice__title">{c.title.ko}</span>
                        <span
                          className="choice__body"
                          style={{ display: "block" }}
                        >
                          {t("collection.size", { n: c.size })} ·{" "}
                          {t("collection.strengthLabel")}{" "}
                          {t(`strength.${c.strength}`)}
                        </span>
                      </span>
                    </label>
                  </li>
                ))}
              </ul>
            )}
          </fieldset>
        ) : null}

        <fieldset className="start__group">
          <legend>{t("start.domainLegend")}</legend>
          <ul className="choice-list choice-list--grid">
            {meta.domains.map((d) => (
              <li key={d.id}>
                <label className={`choice${d.open ? "" : " choice--disabled"}`}>
                  <input
                    type="radio"
                    name="domain"
                    value={d.id}
                    checked={domain === d.id}
                    disabled={!d.open}
                    onChange={() => setDomain(d.id)}
                  />
                  <span>
                    <span className="choice__title">{d.label.ko}</span>
                    {d.open ? null : (
                      <span
                        className="choice__body"
                        style={{ display: "block" }}
                      >
                        {t("start.soon")}
                      </span>
                    )}
                  </span>
                </label>
              </li>
            ))}
          </ul>
        </fieldset>

        <div className="start__submit">
          <button type="submit" className="btn" disabled={!canSubmit}>
            {busy ? t("start.starting") : submitLabel}
            <Icon name="arrowRight" />
          </button>
          {data.data.current.profile_id ? null : (
            <p className="muted start__note">{t("start.anonNote")}</p>
          )}
          <InlineError error={err} />
        </div>
      </form>
    </div>
  );
}
