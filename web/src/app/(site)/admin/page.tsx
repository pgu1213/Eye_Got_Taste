import type { Metadata } from "next";
import { t } from "@/lib/i18n";
import { AdminOverview } from "@/screens/admin/Overview";

export const metadata: Metadata = { title: t("admin.overview") };

export default function Page() {
  return <AdminOverview />;
}
