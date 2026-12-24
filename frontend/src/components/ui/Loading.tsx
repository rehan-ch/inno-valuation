import Image from "next/image";

import "./loading.css";

interface LoadingProps {
  children?: string;
  variant?: "page" | "inline";
}

export function Loading({
  children = "Loading...",
  variant = "page",
}: LoadingProps) {
  if (variant === "inline") {
    return (
      <div
        role="status"
        aria-live="polite"
        className="iv-loading-inline"
      >
        <span
          className="iv-loading-inline-mark"
          aria-hidden="true"
        >
          <Image
            src="/innovaluation-mark.png"
            alt=""
            width={22}
            height={22}
            unoptimized
          />
        </span>

        <span>{children}</span>
      </div>
    );
  }

  return (
    <div
      role="status"
      aria-live="polite"
      className="iv-loading-page"
    >
      <div className="iv-loading-content">
        <div className="iv-loading-visual" aria-hidden="true">
          <div className="iv-loading-orbit" />
          <div className="iv-loading-ring" />

          <div className="iv-loading-logo">
            <Image
              src="/innovaluation-mark.png"
              alt=""
              width={66}
              height={66}
              unoptimized
            />
          </div>
        </div>

        <div className="iv-loading-brand" aria-hidden="true">
          Inno<span>Valuation</span>
        </div>

        <p className="iv-loading-message">{children}</p>

        <div className="iv-loading-dots" aria-hidden="true">
          <span />
          <span />
          <span />
        </div>
      </div>
    </div>
  );
}