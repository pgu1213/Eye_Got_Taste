import type { ReactNode } from "react";
import { SiteShell } from "@/components/Shell";

export default function SiteLayout({ children }: { children: ReactNode }) {
  return <SiteShell>{children}</SiteShell>;
}
