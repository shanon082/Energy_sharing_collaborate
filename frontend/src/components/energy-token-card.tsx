"use client";
import { useCallback, useEffect, useState } from "react";
import { parseEnergyTokens, tokenLoadingLabel, type EnergyToken } from "../lib/energy-token";
import { CopyReference } from "./customer-feedback";
import { withRequestDeadline } from "../lib/request-deadline";
import type { SandboxClient } from "../lib/sandbox";

/** Secret values stay in component memory/authorized DOM; never storage or URLs. */
export function EnergyTokenCard({ client, owner, allocationId, meterId, compact = false }: {
  client: SandboxClient; owner: number; allocationId?: number | null; meterId?: number; compact?: boolean;
}) {
  if (allocationId === null || (allocationId === undefined && meterId === undefined)) return null;
  return <TokenDetails key={`${owner}:${allocationId ?? ""}:${meterId ?? ""}`} client={client} owner={owner} allocationId={allocationId} meterId={meterId} compact={compact} />;
}

function TokenDetails({ client, owner, allocationId, meterId, compact }: {
  client: SandboxClient; owner: number; allocationId?: number; meterId?: number; compact: boolean;
}) {
  const context = `${owner}:${allocationId ?? ""}:${meterId ?? ""}`;
  const [result, setResult] = useState<{ context: string; tokens: EnergyToken[] } | null>(null);
  const tokens = result?.context === context ? result.tokens : null;
  const [error, setError] = useState("");
  const [copyNotice, setCopyNotice] = useState("");
  const [version, setVersion] = useState(0);
  const [busy, setBusy] = useState(true);
  const refresh = useCallback(() => {
    setBusy(true); setError(""); setCopyNotice(""); setVersion(value => value + 1);
  }, []);
  useEffect(() => {
    let active = true;
    const query = allocationId !== undefined ? `?allocation_id=${allocationId}` : meterId ? `?meter_id=${meterId}` : "";
    void withRequestDeadline(() => client.get<unknown>(`meter/energy-tokens/${query}`)).then(value => {
      if (active) setResult({ context, tokens: parseEnergyTokens(value, allocationId ?? undefined) });
    }).catch(() => { if (active) setError("Electricity tokens could not be retrieved. Reconnect and refresh; do not repeat the payment."); })
      .finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, [client, owner, allocationId, meterId, version, context]);
  useEffect(() => {
    if (!tokens?.some(row => row.state === "DELIVERY_PENDING")) return;
    const timer = setInterval(() => { if (document.visibilityState === "visible") refresh(); }, 15000);
    return () => clearInterval(timer);
  }, [tokens, refresh]);
  return <section className={`energy-token-card${compact ? " compact" : ""}`} aria-label="Electricity tokens">
    {busy && <p role="status">Loading electricity token…</p>}
    {error && <p className="error" role="alert">{error}</p>}
    {tokens?.length === 0 && <p className="muted small">No token is available for this allocation.</p>}
    {tokens?.map(row => <div key={row.id} className="token-detail">
      <p><strong>{row.source === "PURCHASE" ? "Payment confirmed · token ready." : "Loan approved · token ready."}</strong></p>
      <label>15-digit electricity token<input className="energy-token-value" readOnly type="text" inputMode="numeric" value={row.token} aria-label="15-digit electricity token" /></label>
      <p className="small">Meter {row.meter_number} · {row.energy_kwh} kWh</p>
      <p role="status">{tokenLoadingLabel(row)}</p>
      {row.state !== "APPLIED" && row.redemption_enabled !== true && <p role="status">Device loading is not available yet. Your allocated energy is retained.</p>}
      <button type="button" className="secondary" onClick={() => {
        setCopyNotice("");
        if (!navigator.clipboard?.writeText) { setCopyNotice("Select the token text and copy it manually."); return; }
        void navigator.clipboard.writeText(row.token).then(() => setCopyNotice("Token copied. Paste only where intended.")).catch(() => setCopyNotice("Select the token text and copy it manually."));
      }}>Copy Token</button>
      <details className="info-disclosure"><summary>Token details</summary><CopyReference value={row.source_reference} /><p>Enter all 15 digits on your linked meter. An internet connection is needed to validate a new token.</p><p>Credit is saved only after the device confirms it. A ready token does not confirm electricity consumption or physical relay contact.</p></details>
    </div>)}
    {copyNotice && <p role="status">{copyNotice}</p>}
    <button type="button" className="secondary" disabled={busy} onClick={refresh}>Refresh delivery status</button>
  </section>;
}
