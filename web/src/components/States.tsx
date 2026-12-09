"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import type { ApiFailure } from "@/api/client";
import { t } from "@/lib/i18n";

export function Loading({ label }: { label?: string }) {
  return (
    <div className="loading" role="status" aria-live="polite">
      <span className="loading__bar" aria-hidden="true" />
      <span>{label ?? t("state.loading")}</span>
    </div>
  );
}

export function EmptyState({
  title,
  body,
  children,
  as: Heading = "h2",
}: {
  title: string;
  body?: string;
  children?: ReactNode;
  as?: "h1" | "h2" | "h3";
}) {
  return (
    <div className="state">
      <Heading>{title}</Heading>
      {body ? <p>{body}</p> : null}
      {children ? <div className="actions">{children}</div> : null}
    </div>
  );
}

/** 오류 하나를 상태(권한 없음, 없음, 연결 실패, 그 밖)로 나눠 보여 준다. */
export function ErrorState({
  error,
  onRetry,
  as = "h1",
}: {
  error: ApiFailure;
  onRetry?: () => void;
  as?: "h1" | "h2";
}) {
  if (error.status === 401) {
    return (
      <EmptyState as={as} title={t("state.unauthTitle")} body={t("state.unauthBody")}>
        <LoginLink />
      </EmptyState>
    );
  }
  if (error.status === 403) {
    return (
      <EmptyState as={as} title={t("state.forbiddenTitle")} body={t("state.forbiddenBody")}>
        <LoginLink />
        <Link className="btn btn--ghost" href="/">
          {t("state.goHome")}
        </Link>
      </EmptyState>
    );
  }
  if (error.status === 404) {
    return (
      <EmptyState as={as} title={t("state.notFoundTitle")} body={t("state.notFoundBody")}>
        <Link className="btn" href="/">
          {t("state.goHome")}
        </Link>
      </EmptyState>
    );
  }
  const body = error.status === 0 ? t("state.offline") : error.message || t("state.errorBody");
  return (
    <EmptyState as={as} title={t("state.errorTitle")} body={body}>
      {onRetry ? (
        <button type="button" className="btn" onClick={onRetry}>
          {t("state.retry")}
        </button>
      ) : null}
      <Link className="btn btn--ghost" href="/">
        {t("state.goHome")}
      </Link>
    </EmptyState>
  );
}

function LoginLink() {
  const next = typeof window === "undefined" ? "/" : window.location.pathname;
  return (
    <Link className="btn" href={`/login?next=${encodeURIComponent(next)}`}>
      {t("state.goLogin")}
    </Link>
  );
}

export function InlineError({ error }: { error: ApiFailure | string | null }) {
  if (!error) return null;
  const msg = typeof error === "string" ? error : error.status === 0 ? t("state.offline") : error.message;
  return (
    <p className="field-error" role="alert">
      {msg}
    </p>
  );
}
