"use client";

import { useEffect, useRef, useState } from "react";
import type { Schemas } from "@/api/client";
import { t } from "@/lib/i18n";

type Props = {
  image: Schemas["ImageRef"];
  alt: string;
  sizes?: string;
  fit?: "cover" | "contain";
  className?: string;
  eager?: boolean;
  onState?: (s: "loading" | "loaded" | "error") => void;
  showMessages?: boolean;
  /** 저작자 표시를 화면이 따로 보여 주면 false (평가, 비교) */
  byline?: boolean;
  /** 버튼 안에 넣을 때는 span (버튼 안에는 div를 둘 수 없다) */
  as?: "div" | "span";
};

/** 참조 이미지 한 장. 불러오는 중과 실패 상태를 직접 보여 준다. */
export function RefImage({
  image,
  alt,
  sizes = "(min-width: 900px) 25vw, 50vw",
  fit = "cover",
  className,
  eager,
  onState,
  showMessages = false,
  byline = true,
  as: Root = "div",
}: Props) {
  const [state, setState] = useState<"loading" | "loaded" | "error">("loading");
  const ref = useRef<HTMLImageElement>(null);
  const cb = useRef(onState);
  cb.current = onState;

  useEffect(() => {
    setState("loading");
    cb.current?.("loading");
    const el = ref.current;
    if (el && el.complete && el.naturalWidth > 0) {
      setState("loaded");
      cb.current?.("loaded");
    }
  }, [image.id]);

  const done = (s: "loaded" | "error") => {
    setState(s);
    cb.current?.(s);
  };

  return (
    <Root
      className={`ref-img${fit === "contain" ? " ref-img--contain" : ""}${className ? ` ${className}` : ""}`}
      data-state={state}
    >
      <img
        ref={ref}
        key={image.id}
        src={image.url_480}
        srcSet={`${image.url_480} 480w, ${image.url_960} 960w`}
        sizes={sizes}
        alt={alt}
        width={image.width ?? undefined}
        height={image.height ?? undefined}
        loading={eager ? "eager" : "lazy"}
        decoding="async"
        onLoad={() => done("loaded")}
        onError={() => done("error")}
      />
      {showMessages && state === "loading" ? (
        <span className="ref-img__msg" aria-hidden="true">
          {t("rate.imageLoading")}
        </span>
      ) : null}
      {byline && image.attribution ? (
        <span className="ref-img__by" title={image.attribution}>
          {image.attribution}
        </span>
      ) : null}
      {state === "error" ? (
        <span className="ref-img__msg" role={showMessages ? "alert" : undefined}>
          {t("rate.imageError")}
        </span>
      ) : null}
    </Root>
  );
}
