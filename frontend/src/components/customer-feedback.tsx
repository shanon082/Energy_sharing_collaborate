"use client";
import { useState } from "react";

export function TestModeNotice() {
  return <p className="test-mode-notice" role="note">Test mode · No real money</p>;
}

export function CopyReference({ value, label = "Reference" }: { value: string; label?: string }) {
  const [notice, setNotice] = useState("");
  return <div className="reference copy-reference"><span>{label}: <span className="selectable-reference">{value}</span></span>
    <button type="button" className="secondary" onClick={() => {
      if (!navigator.clipboard?.writeText) { setNotice("Select the text to copy it."); return; }
      void navigator.clipboard.writeText(value).then(() => setNotice("Copied.")).catch(() => setNotice("Select the text to copy it."));
    }}>Copy {label.toLowerCase()}</button><span role="status">{notice}</span></div>;
}

/** Preserve the actual service error/reference for support without exposing it as the headline. */
export function CustomerError({ message, detail, onRetry }: { message: string; detail?: string | null; onRetry?: () => void }) {
  return <div className="customer-error"><p role="alert">{message}</p>
    {onRetry && <button type="button" className="secondary" onClick={onRetry}>Try again</button>}
    {detail && <details className="info-disclosure"><summary>Error details</summary><CopyReference value={detail} label="Support details" /></details>}
  </div>;
}
