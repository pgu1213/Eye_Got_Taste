import type { Metadata } from "next";
import { t } from "@/lib/i18n";
import { AdminExport } from "@/screens/admin/Export";

export const metadata: Metadata = { title: t("admin.export") };

export default function Page() {
  return <AdminExport />;
}
