import Link from "next/link";
import { SiteShell } from "@/components/Shell";
import { t } from "@/lib/i18n";

export default function NotFound() {
  return (
    <SiteShell>
      <div className="wrap">
        <div className="state">
          <h1>{t("state.notFoundTitle")}</h1>
          <p>{t("state.notFoundBody")}</p>
          <div className="actions">
            <Link className="btn" href="/">
              {t("state.goHome")}
            </Link>
          </div>
        </div>
      </div>
    </SiteShell>
  );
}
