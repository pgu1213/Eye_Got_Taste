import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Markdown } from "@/components/Markdown";
import { cssVars } from "@/screens/GuideScreen";

describe("가이드 미리보기 변수", () => {
  it("--egt-* 변수만 뽑는다", () => {
    const css = `/* x */\n:root {\n  --egt-color-text: #322D27;\n  --egt-border-default: 1.5px solid var(--egt-color-border);\n  --other: red;\n}`;
    expect(cssVars(css)).toEqual({
      "--egt-color-text": "#322D27",
      "--egt-border-default": "1.5px solid var(--egt-color-border)",
    });
  });
});

describe("가이드 본문 그리기", () => {
  it("제목, 목록, 표, 코드를 그린다", () => {
    const html = renderToStaticMarkup(
      <Markdown
        source={"# 가이드\n\n문단 **굵게**\n\n- 하나\n- `둘`\n\n| 토큰 | 값 |\n| --- | --- |\n| `color.text` | #000 |\n"}
      />,
    );
    expect(html).toContain("<h2>가이드</h2>");
    expect(html).toContain("<strong>굵게</strong>");
    expect(html).toContain("<li><code>둘</code></li>");
    expect(html).toContain('<th scope="col">토큰</th>');
    expect(html).toContain("<td><code>color.text</code></td>");
  });

  it("HTML을 글자로만 다룬다", () => {
    const html = renderToStaticMarkup(<Markdown source={'<script>alert(1)</script> <img src=x onerror="y">'} />);
    expect(html).not.toContain("<script>");
    expect(html).not.toContain("<img");
    expect(html).toContain("&lt;script&gt;");
  });
});
