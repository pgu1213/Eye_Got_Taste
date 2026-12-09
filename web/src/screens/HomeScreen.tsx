"use client";

import Link from "next/link";
import { useAppData } from "@/components/AppData";
import { Icon } from "@/components/Icon";
import { TierLegend } from "@/components/Shell";
import { fmtDate, t } from "@/lib/i18n";

function Sample() {
  const rows = [
    ["sampleAttr1", "sampleAttr1Pole", "A"],
    ["sampleAttr2", "sampleAttr2Pole", "M"],
    ["sampleAttr3", "sampleAttr3Pole", "M"],
  ] as const;
  return (
    <figure className="specimen" aria-labelledby="specimen-cap">
      <div className="specimen__head">
        <p className="specimen__title">{t("home.sampleTitle")}</p>
        <div className="tag-row">
          <span className="tag tag--solid">
            {t("collection.strengthLabel")} {t("strength.strong")}
          </span>
          <span className="tag">{t("status.new")}</span>
        </div>
      </div>
      <dl className="specimen__attrs">
        {rows.map(([a, p, tier], i) => (
          <div key={a}>
            <dt>{t(`home.${a}`)}</dt>
            <dd>
              <span
                className="mark mark--draw"
                style={{ ["--i" as string]: i }}
              >
                {t(`home.${p}`)}
              </span>{" "}
              <span className="specimen__side">{t("home.sampleSide")}</span>
            </dd>
            <dd>
              <span className={`tag tag--tier-${tier}`}>
                {t(`tier.${tier}`)}
              </span>
            </dd>
          </div>
        ))}
      </dl>
      <ul className="specimen__tokens">
        {[
          ["color.background", "#D7D1C8"],
          ["color.text", "#322D27"],
          ["color.accent", "#C24B71"],
        ].map(([k, v]) => (
          <li key={k}>
            <span
              className="swatch"
              style={{ background: v }}
              aria-hidden="true"
            />
            <code>{k}</code>
            <span className="mono">{v}</span>
          </li>
        ))}
      </ul>
      <figcaption id="specimen-cap">
        <strong>{t("home.sample")}</strong> {t("home.sampleCaption")}
      </figcaption>
    </figure>
  );
}

export function HomeScreen() {
  const { me } = useAppData();
  const active = me?.sessions.find(
    (s) => s.state === "active" && s.entry_path !== "transfer",
  );
  const draft = me?.profile.drafts[0];
  const approved = me?.profile.approved;

  return (
    <>
      <section className="hero wrap">
        <div className="hero__text">
          <h1 className="hero__title">
            {t("home.titleBefore")}
            <span className="mark mark--draw">{t("home.titleMark")}</span>
            {t("home.titleAfter")}
          </h1>
          <p className="hero__lead">{t("home.lead")}</p>
          <div className="actions hero__actions">
            {active ? (
              <>
                <Link className="btn" href={`/s/${active.id}/rate`}>
                  {t("home.resume")}
                  <Icon name="arrowRight" />
                </Link>
                <Link className="btn btn--ghost" href="/start">
                  {t("home.start")}
                </Link>
              </>
            ) : (
              <Link className="btn" href="/start">
                {t("home.start")}
                <Icon name="arrowRight" />
              </Link>
            )}
            {me && !me.user ? (
              <Link className="btn btn--quiet" href="/login">
                {t("home.login")}
              </Link>
            ) : null}
          </div>
          {active ? (
            <p className="hero__note mono">
              {t("home.resumeMeta", {
                n: active.ratings,
                date: fmtDate(active.updated_at),
              })}
            </p>
          ) : (
            <p className="hero__note">{t("home.timeNote")}</p>
          )}
          {draft || approved ? (
            <p className="hero__links">
              {draft ? (
                <Link href={`/p/${draft.id}/review`}>{t("home.review")}</Link>
              ) : null}
              {approved ? (
                <Link href={`/p/${approved.id}`}>{t("home.collection")}</Link>
              ) : null}
            </p>
          ) : null}
        </div>
        <Sample />
      </section>

      <section className="wrap steps" aria-labelledby="steps-title">
        <h2 id="steps-title">{t("home.stepsTitle")}</h2>
        <ol className="steps__list">
          {(["step1", "step2", "step3"] as const).map((s) => (
            <li key={s}>
              <h3>{t(`home.${s}Title`)}</h3>
              <p>{t(`home.${s}Body`)}</p>
            </li>
          ))}
        </ol>
      </section>

      <section className="wrap honesty" aria-labelledby="honesty-title">
        <div>
          <h2 id="honesty-title">{t("home.honestyTitle")}</h2>
          <p>{t("home.honestyBody")}</p>
        </div>
        <TierLegend />
      </section>
    </>
  );
}
