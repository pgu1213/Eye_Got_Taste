import type { Metadata } from "next";
import type { ReactNode } from "react";
import { AdminNav } from "@/components/AdminNav";
import { t } from "@/lib/i18n";

export const metadata: Metadata = {
  title: { default: t("admin.title"), template: `%s · ${t("admin.title")}` },
};

export default function AdminLayout({ children }: { children: ReactNode }) {
  return (
    <div className="wrap admin">
      <AdminNav />
      <div className="admin__body">{children}</div>
    </div>
  );
}
