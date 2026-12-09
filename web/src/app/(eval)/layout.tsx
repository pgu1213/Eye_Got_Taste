import type { ReactNode } from "react";
import { EvalShell } from "@/components/EvalShell";

/** 평가 화면은 흰색과 회색만 쓴다 (PRD 중립 규정). */
export default function EvalLayout({ children }: { children: ReactNode }) {
  return <EvalShell>{children}</EvalShell>;
}
