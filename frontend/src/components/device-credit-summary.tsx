"use client";
import { useEffect, useState } from "react";
import { measuredFreshness, type MeasuredConsumption } from "../lib/measured-consumption";

export function DeviceCreditSummary({ data, loading, error, onDetails }: {
  data: MeasuredConsumption | null; loading: boolean; error?: string | null; onDetails: () => void;
}) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => { const timer = setInterval(() => setNow(Date.now()), 10000); return () => clearInterval(timer); }, []);
  const sample = data?.device_bound ? data.latest : null;
  const stale = !!error || (data ? measuredFreshness(data, now) !== "RECENT" : true);
  return <section className="device-credit-summary" aria-label="Remaining device credit">
    <div className="device-credit-heading"><h2>Remaining device credit</h2><span>{sample ? stale ? "Last reported" : "Recent reading" : "No reading"}</span></div>
    <strong className="device-credit-amount">{loading && !data ? "Loading…" : (sample?.remaining_credit_kwh == null ? "Unavailable" : `${sample.remaining_credit_kwh} kWh`)}</strong>
    <p>Selected meter · credit reported by the device</p>
    <div className="device-credit-footer"><span>{sample ? `Updated ${new Date(sample.measured_at ?? sample.received_at).toLocaleString()}` : error ? "Reading unavailable. Refresh to try again." : "A device reading is needed to show credit."}</span><button type="button" onClick={onDetails}>My Meter</button></div>
  </section>;
}
