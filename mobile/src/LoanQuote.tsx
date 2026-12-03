import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError, type SessionManager } from "./auth/session.ts";
import type { MeterInfo } from "./api/contracts.ts";
import { LatestRead } from "./api/read-scope.ts";
import { CustomerError } from "../../frontend/src/components/customer-feedback.tsx";
import { dateTime, energy, ugx } from "./format.ts";

type Eligibility = {
  score: number | null;
  eligible: boolean;
  can_apply: boolean;
  reason: string | null;
  calculated_at?: string;
  evidence_updated_at?: string | null;
  factors?: Record<string, number> | null;
  min_loan_ugx?: string;
  max_loan_ugx?: string;
};
type Quote = {
  requested_ugx: string;
  estimated_approved_ugx: string;
  estimated_interest_ugx: string;
  estimated_total_due_ugx: string;
  estimated_energy_kwh: string;
  unallocated_ugx: string;
  interest_rate_percent: string;
  tenure_months: number;
  meter_no: string;
  binding: false;
  application_available: false;
};
type RequestError = { title: string; detail: string; action: "eligibility" | "quote" };

function supportDetails(cause: unknown): string {
  if (cause instanceof ApiError && cause.code) return cause.code;
  return cause instanceof Error ? cause.message : "No additional error information was returned.";
}

function restrictionMessage(eligibility: Eligibility): string {
  const reason = eligibility.reason?.trim().replace(/\s+/g, " ");
  if (!reason) return eligibility.eligible
    ? "A new loan estimate is not available right now."
    : "Your current assessment does not meet the requirements for a loan estimate.";
  if (reason.startsWith("A trusted core assessment source")) {
    return "We cannot confirm your eligibility with the information available. Try again later.";
  }
  if (reason.startsWith("The score source needs review")) {
    return "Your eligibility is being reviewed. Try again later.";
  }
  return reason;
}

function QuoteRow({ title, value }: { title: string; value: string }) {
  return <div className="review-row"><span>{title}</span><strong>{value}</strong></div>;
}

export function LoanQuote({ session, meters, selectedMeter }: {
  session: SessionManager; meters: MeterInfo[] | null; selectedMeter: string | null;
}) {
  const [eligibility, setEligibility] = useState<Eligibility | null>(null);
  const [eligibilityLoading, setEligibilityLoading] = useState(true);
  const [quote, setQuote] = useState<Quote | null>(null);
  const [amount, setAmount] = useState("");
  const [tenure, setTenure] = useState("6");
  const [requestError, setRequestError] = useState<RequestError | null>(null);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const eligibilityReads = useRef(new LatestRead());
  const quoteReads = useRef(new LatestRead());
  const busyRef = useRef(false);

  const loadEligibility = useCallback(async () => {
    const owner = session.identity;
    const ticket = eligibilityReads.current.begin();
    setEligibilityLoading(true);
    setRequestError(null);
    try {
      const value = await session.get<Eligibility>("loans/mobile-eligibility/");
      if (owner === session.identity && eligibilityReads.current.current(ticket)) setEligibility(value);
    } catch (cause) {
      if (owner === session.identity && eligibilityReads.current.current(ticket)) {
        setEligibility(null);
        setRequestError({ title: "Eligibility could not be loaded.", detail: supportDetails(cause), action: "eligibility" });
      }
    } finally {
      if (owner === session.identity && eligibilityReads.current.current(ticket)) setEligibilityLoading(false);
    }
  }, [session]);

  useEffect(() => {
    void loadEligibility();
    const eligibilityScope = eligibilityReads.current;
    const quoteScope = quoteReads.current;
    return () => { eligibilityScope.invalidate(); quoteScope.invalidate(); };
  }, [loadEligibility]);

  const getQuote = async () => {
    if (busyRef.current) return;
    setValidationError(null);
    if (!selectedMeter || !/^\d+$/.test(amount) || amount === "0") {
      setValidationError("Select your meter and enter a whole-UGX amount.");
      return;
    }
    const owner = session.identity;
    const ticket = quoteReads.current.begin();
    busyRef.current = true;
    setBusy(true);
    setRequestError(null);
    setQuote(null);
    try {
      const result = await session.post<Quote>("loans/mobile-quote/", {
        amount_requested: amount, tenure_months: Number(tenure), meter_no: selectedMeter,
      });
      if (owner === session.identity && quoteReads.current.current(ticket)) setQuote(result);
    } catch (cause) {
      if (owner === session.identity && quoteReads.current.current(ticket)) {
        setRequestError({ title: "A loan estimate could not be prepared.", detail: supportDetails(cause), action: "quote" });
      }
    } finally {
      if (owner === session.identity && quoteReads.current.current(ticket)) {
        busyRef.current = false;
        setBusy(false);
      }
    }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    void getQuote();
  };

  return <section className="panel form-panel" aria-busy={eligibilityLoading || busy}>
    <h2>Loan eligibility</h2>
    {requestError && <CustomerError
      message={requestError.title}
      detail={requestError.detail}
      onRetry={() => requestError.action === "eligibility" ? void loadEligibility() : void getQuote()}
    />}
    {eligibilityLoading && !eligibility && <p className="muted" role="status">Checking eligibility…</p>}
    {eligibility && <>
      <p><span className={`status-pill ${eligibility.can_apply ? "" : "pending"}`}>
        {eligibility.can_apply ? "Eligible to request an estimate" : "Not eligible"}
      </span></p>
      <div className="review-row"><span>Borrowing limit</span><strong>{ugx(eligibility.max_loan_ugx)}</strong></div>
      <p className="muted">{eligibility.can_apply
        ? "You can request an estimate up to this limit."
        : restrictionMessage(eligibility)}</p>
      {eligibility.can_apply && <form className="form-panel" onSubmit={submit}>
        <label>Requested amount (UGX)<input inputMode="numeric" value={amount}
          aria-describedby="loan-amount-limit" disabled={busy} onChange={(event) => {
            setAmount(event.target.value); setQuote(null); setRequestError(null); setValidationError(null);
          }} required /></label>
        <p id="loan-amount-limit" className="muted">Limit: {ugx(eligibility.max_loan_ugx)}. Enter whole shillings.</p>
        <label>Repayment term<select value={tenure} disabled={busy} onChange={(event) => {
          setTenure(event.target.value); setQuote(null); setRequestError(null);
        }}>
          {Array.from({ length: 12 }, (_, index) => index + 1).map((months) =>
            <option key={months} value={months}>{months} month{months === 1 ? "" : "s"}</option>)}
        </select></label>
        <p className="muted">Meter: {meters?.find((meter) => meter.meter_number === selectedMeter)?.meter_number || selectedMeter || "Select a meter"}</p>
        {validationError && <p className="error" role="alert">{validationError}</p>}
        <button type="submit" disabled={busy || !selectedMeter}>{busy ? "Preparing estimate…" : "Review estimate"}</button>
      </form>}
      <details className="info-disclosure"><summary>Assessment details</summary>
        <p>Credit score: {eligibility.score === null ? "Unavailable" : `${eligibility.score}%`}</p>
        {eligibility.factors && Object.entries(eligibility.factors).map(([factor, score]) =>
          <div className="list-row" key={factor}><span>{factor.replaceAll("_", " ")}</span><strong>{score}</strong></div>)}
        <p className="muted small">Assessed {dateTime(eligibility.calculated_at || null)} · information updated {dateTime(eligibility.evidence_updated_at || null)}</p>
      </details>
    </>}
    {quote && <div className="quote-box" aria-live="polite">
      <h3>Estimated loan terms</h3>
      <QuoteRow title="Amount requested" value={ugx(quote.requested_ugx)} />
      <QuoteRow title="Estimated principal" value={ugx(quote.estimated_approved_ugx)} />
      <QuoteRow title={`Interest (${quote.interest_rate_percent}%)`} value={ugx(quote.estimated_interest_ugx)} />
      <QuoteRow title="Fees" value="Not included in this estimate" />
      <QuoteRow title="Total estimated repayment" value={ugx(quote.estimated_total_due_ugx)} />
      <QuoteRow title="Repayment term" value={`${quote.tenure_months} months`} />
      <QuoteRow title="Due date" value="Not provided in this estimate" />
      <p className="muted">This is an estimate only. A loan application cannot be submitted here.</p>
      <details className="info-disclosure"><summary>Quote details</summary>
        <p>Meter {quote.meter_no} · estimated energy {energy(quote.estimated_energy_kwh)}</p>
        <p>Estimated amount not allocated after energy rounding: {ugx(quote.unallocated_ugx)}.</p>
      </details>
    </div>}
  </section>;
}
