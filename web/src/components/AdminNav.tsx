"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { t } from "@/lib/i18n";

const ITEMS = [
  ["/admin", "admin.overview"],
  ["/admin/concepts", "admin.concepts"],
  ["/admin/references", "admin.references"],
  ["/admin/annotate", "admin.annotate"],
  ["/admin/agreement", "admin.agreement"],
  ["/admin/export", "admin.export"],
] as const;

export function AdminNav() {
  const path = usePathname();
  return (
    <nav className="admin-nav" aria-label={t("admin.nav")}>
      <ul>
        {ITEMS.map(([href, key]) => (
          <li key={href}>
            <Link href={href} aria-current={path === href ? "page" : undefined}>
              {t(key)}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
