"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { t } from "@/lib/i18n";
import { useAppData } from "./AppData";
import { Wordmark } from "./Wordmark";

function NavLink({ href, children }: { href: string; children: ReactNode }) {
  const path = usePathname();
  const current = href === "/" ? path === "/" : path === href || path.startsWith(`${href}/`);
  return (
    <Link href={href} aria-current={current ? "page" : undefined}>
      {children}
    </Link>
  );
}

export function SiteHeader() {
  const { me } = useAppData();
  const user = me?.user ?? null;
  return (
    <header className="site-header">
      <a className="skip-link" href="#main">
        {t("nav.skip")}
      </a>
      <div className="wrap site-header__inner">
        <Link href="/" className="wordmark">
          <Wordmark />
        </Link>
        <nav className="site-nav" aria-label={t("nav.main")}>
          <ul>
            <li>
              <NavLink href="/how-it-works">{t("nav.howto")}</NavLink>
            </li>
            <li>
              <NavLink href="/me">{t("nav.mine")}</NavLink>
            </li>
            {user?.role === "admin" ? (
              <li>
                <NavLink href="/admin">{t("nav.admin")}</NavLink>
              </li>
            ) : null}
            {user ? null : (
              <li>
                <NavLink href="/login">{t("nav.login")}</NavLink>
              </li>
            )}
          </ul>
        </nav>
      </div>
    </header>
  );
}

export function TierLegend() {
  return (
    <dl className="tier-legend">
      {(["M", "C", "A"] as const).map((k) => (
        <div key={k}>
          <dt>
            <span className={`tag tag--tier-${k}`}>{t(`tier.${k}`)}</span>
          </dt>
          <dd>{t(`tier.${k}_help`)}</dd>
        </div>
      ))}
    </dl>
  );
}

export function SiteFooter() {
  const { meta } = useAppData();
  return (
    <footer className="site-footer">
      <div className="wrap site-footer__inner">
        <div className="stack" style={{ ["--stack" as string]: "8px" }}>
          <p className="wordmark wordmark--lg" aria-hidden="true">
            <Wordmark />
          </p>
          {meta ? (
            <p className="mono muted">
              {t("footer.kb", { version: meta.kb_version })} · {t("footer.refs", { n: meta.release.references })}
            </p>
          ) : null}
          {meta?.release.is_fixture ? <p className="muted">{t("footer.fixture")}</p> : null}
        </div>
        <div>
          <p style={{ fontWeight: 700, marginBottom: 8 }}>{t("footer.tiers")}</p>
          <TierLegend />
        </div>
      </div>
    </footer>
  );
}

export function SiteShell({ children }: { children: ReactNode }) {
  return (
    <>
      <SiteHeader />
      <main id="main" tabIndex={-1}>
        {children}
      </main>
      <SiteFooter />
    </>
  );
}
