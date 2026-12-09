import type { Metadata } from "next";
import { t } from "@/lib/i18n";
import { AdminAnnotate } from "@/screens/admin/Annotate";

export const metadata: Metadata = { title: t("admin.annotTitle") };

export default function Page() {
  return <AdminAnnotate />;
}
