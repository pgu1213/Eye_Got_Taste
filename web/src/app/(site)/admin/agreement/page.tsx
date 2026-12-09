import type { Metadata } from "next";
import { t } from "@/lib/i18n";
import { AdminAgreement } from "@/screens/admin/Agreement";

export const metadata: Metadata = { title: t("admin.agreement") };

export default function Page() {
  return <AdminAgreement />;
}
