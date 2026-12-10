"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { type FormEvent, useState } from "react";
import { api, toFailure, unwrap } from "@/api/client";
import { useAppData } from "@/components/AppData";
import { tMaybe, t } from "@/lib/i18n";

function safeNext(): string {
  const n = new URLSearchParams(window.location.search).get("next");
  return n && n.startsWith("/") && !n.startsWith("//") ? n : "/me";
}

export function AuthScreen({ mode }: { mode: "login" | "signup" }) {
  const router = useRouter();
  const { refreshMe } = useAppData();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [field, setField] = useState<"email" | "password" | null>(null);

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setField(null);
    // 서버에 보내기 전에 이메일 모양부터 확인한다 (noValidate라 브라우저 말풍선 대신 같은 자리에 알린다)
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) {
      setError(t("auth.invalid_email"));
      setField("email");
      return;
    }
    if (password.length < 8) {
      setError(t("auth.short_password"));
      setField("password");
      return;
    }
    setBusy(true);
    try {
      const body = { email: email.trim(), password };
      if (mode === "login") await unwrap(api.POST("/api/v1/auth/login", { body }));
      else await unwrap(api.POST("/api/v1/auth/signup", { body }));
      await refreshMe();
      router.push(safeNext());
    } catch (x) {
      const f = toFailure(x);
      setError(f.status === 0 ? t("state.offline") : tMaybe(`auth.${f.code}`, f.message));
      setField(f.code === "invalid_email" || f.code === "email_taken" ? "email" : null);
      setBusy(false);
    }
  };

  const title = mode === "login" ? t("auth.loginTitle") : t("auth.signupTitle");
  return (
    <div className="wrap auth">
      <header className="page-head">
        <h1>{title}</h1>
        <p className="lead">{mode === "login" ? t("auth.loginNote") : t("auth.signupNote")}</p>
      </header>
      <form className="auth__form" onSubmit={onSubmit} noValidate>
        <div className="field">
          <label htmlFor="email">{t("auth.email")}</label>
          <input
            id="email"
            className="input"
            type="email"
            autoComplete="email"
            inputMode="email"
            required
            value={email}
            aria-invalid={field === "email"}
            aria-describedby={error ? "auth-error" : undefined}
            onChange={(e) => setEmail(e.target.value)}
          />
        </div>
        <div className="field">
          <label htmlFor="password">{t("auth.password")}</label>
          <input
            id="password"
            className="input"
            type="password"
            autoComplete={mode === "login" ? "current-password" : "new-password"}
            required
            minLength={8}
            value={password}
            aria-invalid={field === "password"}
            aria-describedby={`pw-hint${error ? " auth-error" : ""}`}
            onChange={(e) => setPassword(e.target.value)}
          />
          <span className="hint" id="pw-hint">
            {mode === "login" ? t("auth.noReset") : t("auth.passwordHint")}
          </span>
        </div>
        {error ? (
          <p className="field-error" id="auth-error" role="alert">
            {error}
          </p>
        ) : null}
        <button type="submit" className="btn btn--block" disabled={busy}>
          {busy ? t("auth.working") : mode === "login" ? t("auth.loginSubmit") : t("auth.signupSubmit")}
        </button>
        <p className="auth__switch">
          {mode === "login" ? (
            <Link href="/signup">{t("auth.toSignup")}</Link>
          ) : (
            <Link href="/login">{t("auth.toLogin")}</Link>
          )}
        </p>
      </form>
    </div>
  );
}
