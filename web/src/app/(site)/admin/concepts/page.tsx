import type { Metadata } from "next";
import { t } from "@/lib/i18n";
import { AdminConcepts } from "@/screens/admin/Concepts";

export const metadata: Metadata = { title: t("admin.concepts") };

export default function Page() {
  return <AdminConcepts />;
}
