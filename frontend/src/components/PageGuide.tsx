import { useState } from "react";

import { useUi } from "../i18n";

export function PageGuide({
  title,
  summary,
  steps,
}: {
  title: string;
  summary: string;
  steps: { label: string; detail: string }[];
}) {
  const [open, setOpen] = useState(true);
  const { t, guideFor } = useUi();
  const localized = guideFor(title, { summary, steps });

  return (
    <aside className="page-guide" aria-label={`How to use ${title}`}>
      <div className="page-guide-head">
        <span className="page-guide-badge">{t("guide.badge")}</span>
        <strong className="page-guide-summary">{localized.summary}</strong>
        <span className="spacer" />
        <button
          type="button"
          className="btn ghost tiny"
          aria-expanded={open}
          onClick={() => setOpen((current) => !current)}
        >
          {open ? t("guide.hide") : t("guide.show")}
        </button>
      </div>
      {open && (
        <ol className="page-guide-steps">
          {localized.steps.map((step) => (
            <li key={step.label}>
              <strong>{step.label}:</strong> <span>{step.detail}</span>
            </li>
          ))}
        </ol>
      )}
    </aside>
  );
}
