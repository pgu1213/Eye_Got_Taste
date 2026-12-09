import type { Metadata } from "next";
import { t } from "@/lib/i18n";
import { AdminReferences } from "@/screens/admin/References";

export const metadata: Metadata = { title: t("admin.references") };

export default function Page() {
  return <AdminReferences />;
}
