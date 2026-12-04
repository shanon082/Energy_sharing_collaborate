"use client";

import { useEffect, useState, type FormEvent } from "react";
import { demoCountdown, paymentStatusMessage, type Assessment, type SandboxCapabilities, type TestCurrency, type TestEnvironment,
  type TestLoan, type TestMeter, type TestPayment, type TestPolicy, type TestQuote, type PricingStatus } from "../lib/sandbox";

import { CopyReference, CustomerError } from "./customer-feedback";
import { EnergyTokenCard } from "./energy-token-card";
import type { SandboxClient } from "../lib/sandbox";
import { TariffDetails } from "./tariff-details";
import { financeBackAction } from "../lib/finance-navigation";
import { exactDifference, formatEnergy, formatMoney } from "../lib/sandbox-presentation";
import { quoteAvailabilityReason } from "../lib/quote-availability";
import { isActiveCheckout, checkoutExpired, checkoutCountdown } from '../lib/sandbox';

export type ConsumerFinanceView = "home" | "loans" | "apply" | "purchase" | "activity" | "hidden";
export type FinanceDestination = "loans" | "apply" | "purchase" | "activity" | "meters";
export type MobileFinanceProps = {
  client: SandboxClient; owner: number;
  view: ConsumerFinanceView; navigate: (view: FinanceDestination) => void;
  surface?: "web" | "mobile";
  registerBackHandler?: (handler: (() => boolean) | null) => void;
  loanCurrency?: TestCurrency; loanEnvironment?: TestEnvironment; paymentCurrency?: TestCurrency; paymentEnvironment?: TestEnvironment;
  validPaymentAmount?: (value: string) => boolean; initializeAssessment?: () => void;
  demo: boolean; currency: TestCurrency; environment: TestEnvironment; capabilities: SandboxCapabilities;
  pricingStatus: PricingStatus; loanReason: string | null; setupError?: string | null;
  assessment: Assessment | null; assessmentPolicy?: TestPolicy | null; policy: TestPolicy | null; loans: TestLoan[]; payments: TestPayment[];
  meters: TestMeter[]; selectedMeter: TestMeter | null; setSelectedMeter: (id: string) => void;
  onAddMeter?: () => void; purpose: "LOAN" | "PURCHASE";
  amount: string; setAmount: (value: string) => void; quote: TestQuote | null; clearQuote: () => void;
  accepted: boolean; setAccepted: (value: boolean) => void; phone: string; setPhone: (value: string) => void;
  loanId: string; selectLoan: (id: string) => void; repayment: string; setRepayment: (value: string) => void;
  repayAccepted: boolean; setRepayAccepted: (value: boolean) => void;
  blocked: boolean; busy: boolean; refreshing: boolean; offline: boolean; unresolved: boolean; pending: boolean;
  error: string | null; notice: string | null; fetched: string | null; clock: number;
  loaded?: boolean; loansError?: string | null; paymentsError?: string | null;
  purchaseBlockReason?: string | null; repaymentBlockReason?: string | null; retryPayment?: (row: TestPayment) => void;
  validAmount: (value: string) => boolean; validPhone: boolean;
  refresh: () => void; getQuote: (event: FormEvent) => void; submit: () => void; repay: (event: FormEvent) => void;
  checkPayment: (row: TestPayment) => void;
};

/** Display exact strings; no lending calculation or currency conversion occurs here. */
const when = (value: string | null | undefined) => value && Number.isFinite(Date.parse(value)) ? new Date(value).toLocaleString() : "Unavailable";
const label = (status: string) => ({ DISBURSED: "Active", COMPLETED: "Repaid", REJECTED: "Not approved", SETTLED: "Completed", PENDING: "Pending", FAILED: "Failed" }[status] ?? status.toLowerCase().replaceAll("_", " ").replace(/\b\w/g, value => value.toUpperCase()));
function InfoRow({ title, value }: { title: string; value: string }) { return <div className="review-row"><span>{title}</span><strong>{value}</strong></div>; }

export default function SandboxMobileView(p: MobileFinanceProps) {
  const web = p.surface === "web";
  const money = (value: string | null | undefined, currency: TestCurrency) => formatMoney(value, currency);
  const energy = (value: string | null | undefined) => web ? formatEnergy(value) : value == null ? "Unavailable" : `${value} kWh`;
  const [repaymentContext, setRepaymentContext] = useState<{ loan: string; receipt: string | null } | null>(null);
  const [reviewRepayment, setReviewRepayment] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [filter, setFilter] = useState<"all" | "PURCHASE" | "LOAN" | "LOAN_REPAYMENT">("all");
  const [activityPage, setActivityPage] = useState(1);
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [printing, setPrinting] = useState(false);
  const [retryConsent, setRetryConsent] = useState<Record<string, boolean>>({});
  const loaded = p.loaded ?? Boolean(p.fetched);
  const eligibleMeters = p.meters.filter(meter => meter.sandbox_inventory);
  const loanEnvironment = p.loanEnvironment ?? p.capabilities.loanEnvironment ?? p.environment;
  const loanCurrency = p.loanCurrency ?? p.capabilities.loanCurrency ?? p.currency;
  const assessmentPolicy = p.assessmentPolicy ?? p.policy;
  const paymentEnvironment = p.paymentEnvironment ?? p.environment;
  const paymentCurrency = p.paymentCurrency ?? p.currency;
  const validPaymentAmount = p.validPaymentAmount ?? p.validAmount;
  const repaymentAllowed = (loan: TestLoan) => loan.currency === paymentCurrency && loan.environment === paymentEnvironment && loan.repayment_available !== false && p.capabilities.repayments;
  const homePayments = p.payments.filter(row => row.currency === paymentCurrency && row.environment === paymentEnvironment);
  const latestCheckout = [...homePayments].filter(row => isActiveCheckout(row,p.clock)).sort((a,b)=>Date.parse(b.initiated_at)-Date.parse(a.initiated_at))[0];
  const expiredPurchase = homePayments.some(row => row.purpose === 'PURCHASE' && row.meter_id === p.selectedMeter?.id && row.status === 'PENDING' && checkoutExpired(row,p.clock) && !row.checkout?.fulfilled_reference);
  const expiredRepayment = homePayments.some(row => row.purpose === 'LOAN_REPAYMENT' && row.loan_id === p.loanId && row.status === 'PENDING' && checkoutExpired(row,p.clock) && !row.checkout?.fulfilled_reference);
  const repaymentReason = (loan: TestLoan) => {
    if (loan.currency !== paymentCurrency || loan.environment !== paymentEnvironment)
      return loan.repayment_message || `${loan.currency} debt cannot be repaid with ${paymentCurrency} payments. Its original currency and obligation are preserved.`;
    if (!p.capabilities.repayments) return p.capabilities.repaymentMessage || p.capabilities.paymentMessage || 'Repayments are disabled by the server.';
    return loan.repayment_message || 'Repayment is unavailable for this loan; refresh its server status.';
  };
  const currentLoans = p.loans.filter(loan => loan.environment === loanEnvironment);
  const oldLoans = p.loans.filter(loan => loan.environment !== loanEnvironment);
  const currentLoan = currentLoans.find(loan => loan.status === "DISBURSED");
  const selectedLoan = p.loans.find(loan => loan.id === p.loanId && loan.status === "DISBURSED" && repaymentAllowed(loan));
  const ready = p.assessment && p.assessment.score !== null && (!p.assessment.assessment_status || p.assessment.assessment_status === "READY");
  const score = ready && !p.assessment?.starter ? p.assessment?.score : null;
  const allowed = p.purpose === "LOAN" ? p.capabilities.loans : p.capabilities.purchases;
  const reviewReason = !p.selectedMeter?.sandbox_inventory ? "Choose your meter to continue." : quoteAvailabilityReason({ busy: p.busy, refreshing: p.refreshing, offline: p.offline, unresolved: p.unresolved,
    pending: false, blocked: p.blocked, policy: p.policy !== null, allowed, pricing: p.pricingStatus, validAmount: p.validAmount(p.amount),
    purpose: p.purpose, assessmentReady: Boolean(ready), loanReason: p.loanReason, setupError: p.setupError,
    capabilityReason: (p.purpose === "LOAN" ? p.capabilities.loanMessage : p.capabilities.purchaseMessage) || p.capabilities.paymentMessage }) || (p.purpose === 'PURCHASE' ? p.purchaseBlockReason ?? null : null);
  const activeQuote = p.quote?.terms.purpose === p.purpose ? p.quote : null;
  const expired = activeQuote ? Date.parse(activeQuote.expires_at) <= p.clock : false;
  const confirmationReason = reviewReason || (expired ? "This quote expired. Get fresh terms." : !p.accepted ? "Accept the displayed terms to continue." :
    p.view === 'purchase' && !p.demo && !p.validPhone ? "Enter a valid payer phone number." : null);
  const repaymentReviewReason = p.busy ? "A request is in progress." : p.offline ? "Reconnect to repay." :
    p.repaymentBlockReason ? p.repaymentBlockReason : p.refreshing ? "Refreshing loan balances…" :
    !p.capabilities.repayments ? p.capabilities.repaymentMessage || p.capabilities.paymentMessage || "Repayments are disabled by the server." :
    !selectedLoan ? "Choose an active loan in the payment currency. EUR receipts cannot repay UGX debt." :
    !validPaymentAmount(p.repayment) ? "Enter a positive repayment in the displayed currency and precision." :
    p.blocked ? "Account capabilities are unavailable. Refresh to retry." : null;
  const repaymentConfirmationReason = repaymentReviewReason || (!p.repayAccepted ? "Accept the repayment terms to continue." :
    !p.demo && !p.validPhone ? "Enter a valid payer phone number." : null);
  const lastRepayment = (id: string) => p.payments.find(row => row.loan_id === id)?.reference ?? null;
  const showRepayment = !!repaymentContext && !!selectedLoan && repaymentContext.loan === p.loanId &&
    repaymentContext.receipt === lastRepayment(p.loanId);
  const activityRows = [
    ...currentLoans.filter(loan => web || loan.status === "DISBURSED" || loan.status === "COMPLETED")
      .map(loan => ({ kind: "LOAN" as const, id: loan.id, date: loan.created_at ?? loan.due_at, loan })),
    ...p.payments.filter(payment => payment.environment === paymentEnvironment)
      .map(payment => ({ kind: payment.purpose as "PURCHASE" | "LOAN_REPAYMENT", id: payment.reference, date: payment.initiated_at, payment })),
  ].sort((a, b) => Date.parse(b.date) - Date.parse(a.date));
  const filteredActivity = activityRows.filter(row => {
    const date = Number.isFinite(Date.parse(row.date)) ? new Date(row.date).toISOString().slice(0, 10) : "";
    return (filter === "all" || row.kind === filter) && (!startDate || date >= startDate) && (!endDate || date <= endDate);
  });
  const activityPageSize = 10;
  const activityPages = Math.max(1, Math.ceil(filteredActivity.length / activityPageSize));
  const currentPage = Math.min(activityPage, activityPages);
  const visibleActivity = filteredActivity.slice((currentPage - 1) * activityPageSize, currentPage * activityPageSize);
  const chooseRepayment = (loan: TestLoan) => {
    p.selectLoan(loan.id); setRepaymentContext({ loan: loan.id, receipt: lastRepayment(loan.id) }); setReviewRepayment(false); p.navigate("loans");
  };
  useEffect(() => {
    if (!p.registerBackHandler) return;
    const handle = () => {
      const action = financeBackAction({ view: p.view, busy: p.busy, pending: p.pending,
        hasQuote: !!activeQuote, confirming, repaying: showRepayment, reviewingRepayment: reviewRepayment });
      if (action === "none") return false;
      if (action === "terms") setConfirming(false);
      if (action === "amount") { p.clearQuote(); setConfirming(false); }
      if (action === "repayment") { setReviewRepayment(false); p.setRepayAccepted(false); }
      if (action === "loans") { setRepaymentContext(null); p.navigate("loans"); }
      return true;
    };
    p.registerBackHandler(handle);
    return () => p.registerBackHandler?.(null);
  }, [p, activeQuote, confirming, showRepayment, reviewRepayment]);
  const disclosure = p.demo ? "Local demo. No real money will be deducted." : "MTN Sandbox Environment. No real money will be deducted. Test phone stand-ins: 256771234560 for success, 256771234561 for failure, 256771234562 for ongoing confirmation. These map to MTN test numbers.";
  const phoneField = !p.demo && <label>Payer phone number<input type="tel" inputMode="tel" autoComplete="tel" value={p.phone} onChange={e => p.setPhone(e.target.value)} placeholder="256771234560" required /><small className="muted">Use 07XXXXXXXX or 2567XXXXXXXX. Official MTN sandbox test numbers are also accepted. Never enter a PIN.</small></label>;
  const assessmentCard = <section className="panel credit-summary" aria-label="Credit overview">
    <div className="section-title"><h2>Credit overview</h2>{ready && <span className={`status-pill ${p.assessment?.eligible ? "" : "pending"}`}>{p.assessment?.eligible ? "Eligible" : "Not eligible"}</span>}</div>
    <div className="credit-summary-grid"><div><span className="muted">Credit score</span><strong className="credit-score">{!loaded ? "…" : score ?? "—"}{score != null && <small>%</small>}</strong></div><div><span className="muted">Borrowing limit</span><strong className="credit-limit">{money(p.assessment?.maximum, loanCurrency)}</strong><button type="button" className="text-button" onClick={() => p.navigate("apply")}>View loan options</button></div></div>
    {p.assessment?.eligible && <p className="muted small">You can apply up to your borrowing limit.</p>}
    {!ready && loaded && <p className="muted">Assessment {p.assessment?.assessment_status?.toLowerCase() || "unavailable"}. Link your meter and refresh.</p>}
    {!ready && p.selectedMeter && p.initializeAssessment && <button type="button" className="secondary" disabled={p.busy || p.offline} onClick={p.initializeAssessment}>Check eligibility</button>}
    {p.assessment?.starter && <p className="muted small">Starter allowance; no established credit score yet.</p>}
    <details className="info-disclosure"><summary>How your score is calculated</summary>
      <p>{loanCurrency === "UGX" ? "Demo assessment — simulated account information." : "Sandbox assessment."} No questionnaire is needed.</p>
      {Object.entries(p.assessment?.factors ?? {}).map(([key, value]) => <InfoRow key={key} title={key.replaceAll("_", " ")} value={`${value}${p.assessment?.categories?.[key] ? ` · ${p.assessment.categories[key]}` : ""}`} />)}
      <InfoRow title="Purchase contribution" value={p.assessment?.purchase_points == null ? "Unavailable" : `${p.assessment.purchase_points} points`} />
      <p className="small">Assessed {when(p.assessment?.assessed_at)}</p>
      {assessmentPolicy && <p className="small">Settled billed purchases: {money(p.assessment?.qualifying_billed_test ?? p.assessment?.qualifying_billed_eur, loanCurrency)}. One point per {money(assessmentPolicy.purchase_per_point, loanCurrency)}, capped at {assessmentPolicy.purchase_score_cap}. Refreshing does not award points.</p>}
    </details>
  </section>;

  const checkoutActions = (row: TestPayment) => <>
    {row.checkout?.retry_available && p.retryPayment && <div className="checkout-retry"><p>The earlier attempt remains under review. A new sandbox authorization will use the same frozen {money(row.amount, row.currency)} instruction. At most one attempt can fulfill it. No real money is collected.</p>{phoneField}<label className="check-row"><input type="checkbox" checked={retryConsent[row.reference] === true} onChange={event => setRetryConsent(previous => ({...previous, [row.reference]: event.target.checked}))} />I understand and explicitly request another sandbox attempt.</label><button type="button" disabled={p.busy || p.refreshing || p.offline || !(row.purpose === "PURCHASE" ? p.capabilities.purchases : p.capabilities.repayments) || !retryConsent[row.reference]} onClick={() => p.retryPayment?.(row)}>Start a new sandbox attempt</button></div>}
    {row.status === "PENDING" && <button type="button" className="secondary" disabled={p.busy || p.refreshing || p.offline || (row.provider === "LOCAL_DEMO" && demoCountdown(row, p.clock) !== 0)} onClick={() => p.checkPayment(row)}>Check payment status</button>}
  </>;

  const paymentCard = (row: TestPayment) => <article className="panel payment-card" key={row.reference}>
    <div className="section-title"><h3>{row.purpose === "PURCHASE" ? "Electricity purchase" : "Loan repayment"}</h3><span className={`status-pill ${row.status === "PENDING" ? "pending" : row.status === "FAILED" ? "neutral" : ""}`}>{row.checkout?.business_effect === "ADDITIONAL_AUTHORIZATION_REVIEW" ? "Under review" : row.status === "PENDING" ? paymentStatusMessage(row,p.clock) : label(row.status)}</span></div>
    <strong className="payment-amount">{money(row.amount, row.currency)}</strong><p className="muted small">{when(row.initiated_at)} · {row.provider === "MTN_SANDBOX" ? "MTN Sandbox" : row.currency === "UGX" ? "UGX demo" : "EUR test"}</p>
    {row.status === "PENDING" && <p role="status">{paymentStatusMessage(row,p.clock)} {checkoutExpired(row,p.clock) ? 'This checkout is closed. The saved provider reference remains under reconciliation; MTN cancellation is not confirmed.' : 'No payment is complete until the server confirms it.'}</p>}
    {row.status === "SETTLED" && <p className="small">{row.checkout?.business_effect === 'ADDITIONAL_AUTHORIZATION_REVIEW' ? row.checkout.message : row.provider === "LOCAL_DEMO" ? "Demo payment successful. No real money was deducted." : paymentStatusMessage(row,p.clock)}</p>}
    {row.status === "SETTLED" && row.purpose === "PURCHASE" && <EnergyTokenCard compact={web} client={p.client} owner={p.owner} allocationId={row.allocation_id} />}
    {row.status === "FAILED" && <p className="muted">Payment failed. Review the receipt before trying again.</p>}
    {row.status === "PENDING" && row.environment !== p.environment && <p className="muted small">This earlier payment belongs to a different test environment. It has not been cancelled or converted.</p>}
    <details className="info-disclosure"><summary>Receipt details</summary>{row.status === 'PENDING' && checkoutExpired(row,p.clock) && <p>Unresolved provider evidence is retained separately for review. Cancelling this checkout does not confirm provider cancellation or apply a payment.</p>}<CopyReference value={row.reference} /><InfoRow title="Meter" value={p.meters.find(meter => meter.id === row.meter_id)?.meter_number ?? `Meter ID ${row.meter_id}`} />
      {row.purpose === "PURCHASE" ? <><InfoRow title="Billed amount" value={money(row.billed, row.currency)} /><InfoRow title="Rounding remainder" value={money(row.residual, row.currency)} /><InfoRow title="Cloud energy allocated" value={row.allocated_kwh == null ? "Unavailable" : `${row.allocated_kwh} kWh`} /></> : <><InfoRow title="Applied to debt" value={money(row.applied, row.currency)} /><InfoRow title={row.authorization_policy ? "Unapplied test amount" : "Excess received"} value={money(row.excess, row.currency)} /></>}
      {row.provider_receipt && p.view !== "home" && <><InfoRow title="Provider transaction" value={row.provider_receipt.transaction_id ?? 'Pending'} /><p className="small">MTN Sandbox Environment. No real money was deducted.</p></>}
      <TariffDetails pricing={row.pricing} currency={row.currency} />
      <p className="muted small">Remainders and excess are recorded for reconciliation. Cloud allocation does not confirm physical delivery.</p><InfoRow title="Settled" value={when(row.settled_at)} />{row.reconciliation_error && <p className="muted">Confirmation check: {row.reconciliation_error}</p>}
      <CopyReference label="Support reference" value={row.client_request_id} />{row.checkout && <><CopyReference label="Related payment" value={row.checkout.operation_reference} />{row.checkout.replaces_reference && <InfoRow title="Earlier attempt" value={row.checkout.replaces_reference} />}{row.checkout.fulfilled_reference && <InfoRow title="Fulfilled by" value={row.checkout.fulfilled_reference} />}</>}
    </details>
    {checkoutActions(row)}
  </article>;

  const loanCard = (loan: TestLoan, historical = false) => <article className="panel loan-card" key={loan.id}>
    <div className="section-title"><h3>Electricity loan</h3><span className={`status-pill ${loan.status === "REJECTED" ? "pending" : "neutral"}`}>{label(loan.status)}</span></div>
    <p className="muted small">Meter {p.meters.find(meter => meter.id === loan.meter_id)?.meter_number ?? loan.meter_id}{historical ? ` · ${loan.currency} test history` : ""}</p>
    <span className="muted small">Outstanding balance</span><strong className="loan-balance">{money(loan.outstanding, loan.currency)}</strong>
    <InfoRow title={web && loan.status === "REJECTED" ? "Requested principal" : "Principal"} value={money(loan.principal, loan.currency)} />
    {<>
      <InfoRow title={loan.status === "REJECTED" ? "Quoted total (not owed)" : "Total due"} value={money(loan.total_due, loan.currency)} />
      <InfoRow title="Repayments applied" value={money(loan.applied_repayments ?? exactDifference(loan.total_due, loan.outstanding), loan.currency)} />
      <InfoRow title="Due date" value={when(loan.due_at)} />
    </>}
    {(!web || loan.status === "REJECTED") && <p className="muted small">{loan.reason}</p>}
    {web && loan.status !== "REJECTED" && !loan.allocation_id && <p className="muted small">Token unavailable for this historical transaction.</p>}
    {loan.allocation_id && <details className="info-disclosure"><summary>Electricity token & delivery</summary><EnergyTokenCard compact client={p.client} owner={p.owner} allocationId={loan.allocation_id} /></details>}
    {loan.status === "DISBURSED" && !repaymentAllowed(loan) && <p role="status">{repaymentReason(loan)}</p>}
    {repaymentAllowed(loan) && loan.status === "DISBURSED" && <button type="button" className="primary-button" disabled={!p.capabilities.repayments || (web && Number(loan.outstanding) <= 0)} onClick={() => chooseRepayment(loan)}>{"Make a repayment"}</button>}
    <details className="info-disclosure"><summary>Loan details & repayments</summary><CopyReference value={loan.id} />{web && <p>{loan.reason}</p>}<TariffDetails pricing={loan.terms.pricing} currency={loan.currency} /><InfoRow title="Cloud allocation" value={loan.allocated_kwh == null ? (web ? "Unavailable" : "None") : web ? energy(loan.allocated_kwh) : `${loan.allocated_kwh} kWh`} /><InfoRow title="Closed" value={when(loan.closed_at)} />
      {p.payments.filter(row => row.loan_id === loan.id).map(row => <div className="list-row" key={row.reference}><span>{label(row.status)}<small>Applied {money(row.applied, row.currency)} · excess {money(row.excess, row.currency)}</small></span><strong>{money(row.amount, row.currency)}</strong></div>)}
      <p className="muted small">Cloud allocation is separate from physical meter delivery.</p>
    </details>
  </article>;

  if (p.view === "hidden") return null;
  return <section className="mobile-finance" aria-label="Energy finance">
    {(!web || p.view !== "purchase") && <div className="finance-toolbar"><span className="muted small">{p.refreshing ? "Updating…" : p.fetched ? `Checked ${new Date(p.fetched).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}` : loaded ? "Account data unavailable" : "Loading your account…"}</span><button type="button" className="text-button" disabled={p.busy || p.refreshing} onClick={p.refresh}>Refresh</button></div>}
    {(p.offline || (p.error && p.fetched)) && <p className="stale" role="status">Displayed records may be out of date. Last updated {when(p.fetched)}.</p>}
    {p.error && <CustomerError message="Some account information could not be updated. Refresh before continuing." detail={p.error} onRetry={p.refresh} />}
    {p.notice && !p.pending && <p className="tag" role="status">{p.notice}</p>}
    {p.unresolved && !p.pending && <p role="status">A previous request needs checking. Refresh before starting another.</p>}
    {latestCheckout && p.view !== 'apply' && <aside className="pending-summary" aria-label="Current checkout"><strong>{paymentStatusMessage(latestCheckout,p.clock)}</strong><p>{latestCheckout.purpose === 'PURCHASE' ? 'Purchase' : 'Repayment'} · {money(latestCheckout.amount,latestCheckout.currency)} · {checkoutCountdown(latestCheckout,p.clock) == null ? 'Status saved' : `${checkoutCountdown(latestCheckout,p.clock)} seconds left`}</p><button type="button" className="text-button" onClick={()=>p.navigate('activity')}>View payment details</button></aside>}

    {p.view === "home" && <>
      <section className="panel"><div className="section-title"><h2>Outstanding loan balance</h2><button className="text-button" onClick={() => p.navigate("loans")}>My Loans</button></div>
        {p.loansError ? <p role="alert">Balance unavailable. Refresh to try again.</p> : !loaded ? <p role="status">Loading loans…</p> : currentLoan ? <><strong className="loan-balance">{money(currentLoan.outstanding, currentLoan.currency)}</strong><p className="muted">Loan for meter {p.meters.find(m => m.id === currentLoan.meter_id)?.meter_number ?? currentLoan.meter_id} · Due {when(currentLoan.due_at)}</p></> : <p>No active loan in {loanCurrency}.</p>}
      </section>
      <div className="home-actions"><button className="action-tile" onClick={() => p.navigate("purchase")}>Buy Units</button><button className="action-tile" onClick={() => p.navigate("apply")}>Apply for Loan</button></div>
      <section className="panel"><div className="section-title"><h2>Recent activity</h2><button className="text-button" onClick={() => p.navigate("activity")}>View all</button></div>{homePayments.length ? homePayments.slice(0, 3).map(row => <div className="list-row" key={row.reference}><span>{row.purpose === "PURCHASE" ? "Electricity purchase" : "Loan repayment"}<small>{when(row.initiated_at)} · {paymentStatusMessage(row,p.clock)}</small></span><strong>{money(row.amount, row.currency)}</strong></div>) : <p className="muted">{loaded ? p.paymentsError ? "Activity unavailable. Refresh to try again." : "No payments yet." : "Loading activity…"}</p>}</section>
    </>}

    {(p.view === "loans" || p.view === "apply") && <div className="segmented-control" aria-label="Loan section"><button aria-pressed={p.view === "loans"} onClick={() => { setRepaymentContext(null); p.navigate("loans"); }}>My Loans</button><button aria-pressed={p.view === "apply"} onClick={() => { setConfirming(false); p.navigate("apply"); }}>Apply for Loan</button></div>}
    {p.view === "loans" && <>
      {showRepayment ? <section className="panel"><button type="button" className="text-button" onClick={() => setRepaymentContext(null)}>← My Loans</button><h2>Pay Loan</h2>
        {(reviewRepayment ? repaymentConfirmationReason : repaymentReviewReason) && <p role="status">{reviewRepayment ? repaymentConfirmationReason : repaymentReviewReason}</p>}
        <form className="form-panel" onSubmit={event => { if (!reviewRepayment) { event.preventDefault(); setReviewRepayment(true); } else p.repay(event); }}>
          {!reviewRepayment ? <><label>Your loan<select value={p.loanId} onChange={event => { p.selectLoan(event.target.value); setRepaymentContext({ loan: event.target.value, receipt: lastRepayment(event.target.value) }); setReviewRepayment(false); }} required><option value="">Choose a loan</option>{p.loans.filter(loan => loan.status === "DISBURSED" && repaymentAllowed(loan)).map(loan => <option key={loan.id} value={loan.id}>{money(loan.outstanding, loan.currency)} · Meter {p.meters.find(m => m.id === loan.meter_id)?.meter_number ?? loan.meter_id}</option>)}</select></label>{selectedLoan && <><InfoRow title="Outstanding" value={money(selectedLoan.outstanding, paymentCurrency)} /><button type="button" className="secondary" onClick={() => { p.setRepayment(selectedLoan.outstanding); p.setRepayAccepted(false); }}>Pay full balance</button></>}<label>Repayment amount ({paymentCurrency})<input inputMode={paymentCurrency === "UGX" ? "numeric" : "decimal"} value={p.repayment} onChange={event => { p.setRepayment(event.target.value); p.setRepayAccepted(false); }} required /></label><button type="submit" disabled={repaymentReviewReason !== null}>Review repayment</button></> : <>
            <InfoRow title="Repayment amount" value={money(p.repayment, paymentCurrency)} /><InfoRow title="Outstanding" value={money(selectedLoan?.outstanding, paymentCurrency)} /><p className="muted small">Repayment reduces this loan only. Any excess is recorded for reconciliation, with no automatic refund or energy credit.</p>{phoneField}<p className="payment-disclosure">{disclosure}</p><label className="check-row"><input type="checkbox" checked={p.repayAccepted} onChange={event => p.setRepayAccepted(event.target.checked)} />I accept these test repayment terms and request a new repayment.</label>{expiredRepayment && <p role="status">This starts a separate repayment. Earlier expired attempts may still complete. To retry the same operation, use its saved receipt in Activity.</p>}<button type="submit" disabled={repaymentConfirmationReason !== null}>{p.busy ? "Submitting…" : "Confirm repayment"}</button><button type="button" className="secondary" disabled={p.busy} onClick={() => { setReviewRepayment(false); p.setRepayAccepted(false); }}>Edit amount</button>
          </>}
        </form>
      </section> : <>{!loaded ? <p role="status">Loading loans…</p> : p.loansError ? <p role="alert">{p.loansError} <button type="button" onClick={p.refresh}>Retry loans</button></p> : currentLoans.length ? web ? <>
        {currentLoans.filter(loan => loan.status === "DISBURSED").map(loan => loanCard(loan))}
        {currentLoans.some(loan => loan.status !== "DISBURSED") && <section className="panel"><h2>Completed and declined</h2>
          {currentLoans.filter(loan => loan.status !== "DISBURSED").map(loan => loanCard(loan))}</section>}
      </> : currentLoans.map(loan => loanCard(loan)) : <section className="panel empty-card"><h2>No loan applications yet</h2><p className="muted">See your borrowing options and review the terms.</p><button onClick={() => p.navigate("apply")}>Apply for Loan</button></section>}</>}
      {p.payments.filter(row => row.purpose === "LOAN_REPAYMENT" && row.environment === p.environment && (!p.loanId || row.loan_id === p.loanId)).slice(0, 1).map(paymentCard)}
      {oldLoans.length > 0 && <details className="panel info-disclosure"><summary>Earlier test-currency loans</summary>{oldLoans.map(loan => loanCard(loan, true))}</details>}
    </>}

    {(p.view === "apply" || p.view === "purchase") && <>
      {(p.view === "purchase" || p.capabilities.loans) && <ol className="loan-stepper">{["Amount", "Review", "Confirm"].map((name, index) => { const step = !activeQuote ? 0 : confirming ? 2 : 1; return <li key={name} className={index === step ? "current" : index < step ? "done" : ""} aria-current={index === step ? "step" : undefined}><span>{index + 1}</span>{name}</li>; })}</ol>}
      {p.view === "apply" && !p.capabilities.loans && <section className="panel" role="status"><h2>Loan applications unavailable</h2><p>{p.capabilities.loanMessage || p.loanReason || "The server has not enabled loan applications in this mode."}</p><p>Existing loans remain in My Loans.</p><button type="button" className="secondary" onClick={() => p.navigate("loans")}>My Loans</button></section>}
      {p.view === "purchase" && p.capabilities.newPaymentsPaused && <section className="panel" role="status"><h2>Test purchases paused</h2><p>{p.capabilities.purchaseMessage || "New instructions are paused by backend configuration. Existing receipts and pending recovery remain available."}</p></section>}
      {!p.selectedMeter?.sandbox_inventory && <section className="panel empty-card"><p>{eligibleMeters.length ? "Choose a meter to continue." : "Add a meter to buy units or request a loan."}</p><button type="button" onClick={() => p.onAddMeter ? p.onAddMeter() : p.navigate("meters")}>{eligibleMeters.length ? "Choose meter" : "Add a meter"}</button></section>}
      <>
        {p.view === "apply" && assessmentCard}
        {!activeQuote ? <form className="panel form-panel" onSubmit={event => { setConfirming(false); p.getQuote(event); }}><h2>{web ? p.view === "apply" ? "Request a loan" : "Buy Units" : p.view === "apply" ? "How much do you need?" : "How much would you like to buy?"}</h2><label>Amount ({p.currency})<input aria-label={p.currency === "UGX" ? "Amount (UGX)" : "Amount (EUR TEST)"} type="number" min={p.view === "purchase" && p.currency === "UGX" ? 100 : undefined} step={p.currency === "UGX" ? 1 : "0.01"} inputMode={p.currency === "UGX" ? "numeric" : "decimal"} value={p.amount} onChange={event => p.setAmount(event.target.value)} required /></label>{!web && <p className="muted small">{p.currency === "UGX" ? "Enter whole shillings." : "Use EUR test amounts."} Range {money(p.policy?.minimum, p.currency)}–{money(p.policy?.maximum, p.currency)}.</p>}{p.view === "apply" && web && <p className="muted small">Borrowing limit: {money(p.assessment?.maximum, loanCurrency)}.</p>}{p.view === "apply" && !web && <p className="muted small">Eligibility is checked when you submit.</p>}{reviewReason && <p id={p.view === "apply" && p.loanReason ? "loan-eligibility-reason" : "quote-availability-reason"} className="eligibility-reason" role="status">{reviewReason}</p>}<button type="submit" aria-describedby={web && p.view === "apply" && p.loanReason ? "loan-eligibility-reason" : undefined} disabled={reviewReason !== null}>{p.busy ? "Getting quote…" : "Review terms"}</button></form> : <section className="panel form-panel"><h2>{p.view === "apply" ? confirming ? "Confirm your application" : "Review loan terms" : "Review your purchase"}</h2>
          <div className="quote-summary"><InfoRow title={p.view === "apply" ? "Loan principal" : "Payment amount"} value={money(activeQuote.terms.amount, p.currency)} /><InfoRow title={web ? "Estimated energy" : "Cloud energy"} value={energy(activeQuote.terms.energy_kwh)} />{web && p.view === "purchase" && <InfoRow title="Quoted total" value={money(activeQuote.terms.pricing?.breakdown.total ?? activeQuote.terms.billed, p.currency)} />}{p.view === "apply" && <><InfoRow title={`Interest (${activeQuote.terms.policy.interest_percent}%)`} value={money(activeQuote.terms.interest, p.currency)} /><InfoRow title="Fee" value={money(activeQuote.terms.fee, p.currency)} /><InfoRow title="Due date" value={when(activeQuote.terms.due_at ?? null)} /><InfoRow title="Loan term" value={`${activeQuote.terms.policy.due_days} days`} /><div className="quote-total"><span>{web ? "Total due" : "Total repayment"}</span><strong>{money(activeQuote.terms.total_due, p.currency)}</strong></div></>}</div>
          {p.view === 'apply' && activeQuote.terms.policy.repayment_message && <p role="status">{activeQuote.terms.policy.repayment_message}</p>}
          <details className="info-disclosure"><summary>Pricing details</summary>{activeQuote.terms.policy.authorization && <p>MTN Sandbox Environment. No real money will be deducted. The accepted UGX tariff determines the energy allocation.</p>}{activeQuote.terms.pricing ? <TariffDetails pricing={activeQuote.terms.pricing} currency={p.currency} /> : <InfoRow title="Original fixed price per kWh" value={money(activeQuote.terms.policy.rate_per_kwh, p.currency)} />}<InfoRow title="Billed" value={money(activeQuote.terms.billed, p.currency)} /><InfoRow title="Rounding remainder" value={money(activeQuote.terms.residual, p.currency)} /><p>Remainder retained for reconciliation; no automatic refund or energy conversion.</p></details>
          {p.view === "apply" && <p>Overdue charge: {activeQuote.terms.policy.penalty_percent}%. This loan uses a simulated eligibility assessment.</p>}
          <p className={expired ? "error" : "muted small"}>{expired ? "This quote expired. Get a fresh quote." : `Quote valid until ${when(activeQuote.expires_at)}`}</p>
          {p.view === "purchase" && phoneField}<p className="payment-disclosure">{p.view === "apply" ? "Test loan · credit is saved on your meter only after device confirmation." : disclosure}</p>
          {!confirming && <label className="check-row"><input type="checkbox" checked={p.accepted} onChange={event => p.setAccepted(event.target.checked)} />I accept these test terms.</label>}
          {p.view === "purchase" && expiredPurchase && <p role="status">Confirm purchase starts a new operation using this quote. Earlier expired attempts may still complete. To retry the original operation and its saved tariff, use its receipt in Activity.</p>}
          {confirmationReason && <p role="status">{confirmationReason}</p>}
          <button type="button" disabled={confirmationReason !== null} onClick={() => { if (p.view === "apply" && !confirming) setConfirming(true); else p.submit(); }}>{p.busy ? "Submitting…" : p.view === "apply" ? confirming ? "Submit application" : "Continue" : "Confirm purchase"}</button>
          <button type="button" className="secondary" disabled={p.busy} onClick={() => { p.clearQuote(); setConfirming(false); }}>Edit amount</button>
        </section>}
      </>
      {p.view === "purchase" && p.payments.filter(row => row.purpose === "PURCHASE" && row.environment === paymentEnvironment && row.meter_id === p.selectedMeter?.id).slice(0, 1).map(paymentCard)}
      {p.view === "apply" && p.notice && <button className="secondary" onClick={() => p.navigate("loans")}>View loan decision →</button>}
    </>}

    {p.view === "activity" && <><h2>History</h2>
      <div className="receipt-filters" aria-label="Transaction filters">{([["all", "All"], ["PURCHASE", "Purchases"], ["LOAN", "Loan decisions"], ["LOAN_REPAYMENT", "Repayments"]] as const).map(([value, name]) => <button key={value} className="secondary" aria-pressed={filter === value} onClick={() => { setFilter(value); setActivityPage(1); }}>{name}</button>)}</div>
      <div className="activity-filters"><label>From<input type="date" value={startDate} onChange={event => { setStartDate(event.target.value); setActivityPage(1); }} /></label>
        <label>To<input type="date" value={endDate} onChange={event => { setEndDate(event.target.value); setActivityPage(1); }} /></label>
        <button type="button" className="secondary" onClick={() => { setFilter("all"); setStartDate(""); setEndDate(""); setActivityPage(1); }}>Reset filters</button>
        <button type="button" className="secondary" onClick={() => { setPrinting(true); window.setTimeout(() => { window.print(); setPrinting(false); }, 100); }}>Print statement</button>
      </div>
      {!loaded && !p.error ? <p role="status">Loading transactions…</p> : p.fetched ? <>
        {visibleActivity.map(row => row.kind === "LOAN" ? <article className="panel transaction-card" key={row.id}>
          <div className="section-title"><h3>Loan decision · electricity</h3><span className="status-pill">{label(row.loan.status)}</span></div>
          <p className="muted small">{when(row.loan.created_at)} · Meter {p.meters.find(meter => meter.id === row.loan.meter_id)?.meter_number ?? row.loan.meter_id}</p>
          <strong>{money(row.loan.principal, row.loan.currency)}</strong>
          <p>{row.loan.status === "REJECTED" ? "No energy allocated." : `${energy(row.loan.allocated_kwh)} allocated to cloud entitlement; this is not cash.`}</p>
          <details className="info-disclosure"><summary>View details</summary><CopyReference value={row.loan.id} /><InfoRow title="Total due" value={money(row.loan.total_due, row.loan.currency)} /><InfoRow title="Outstanding" value={money(row.loan.outstanding, row.loan.currency)} /><p>{row.loan.reason}</p></details>
        </article> : <article className="panel transaction-card" key={row.id}>
          <div className="section-title"><h3>{row.kind === "PURCHASE" ? "Electricity purchase" : "Loan repayment"}</h3><span className={`status-pill ${row.payment.status === "PENDING" ? "pending" : ""}`}>{row.payment.checkout?.business_effect === "ADDITIONAL_AUTHORIZATION_REVIEW" ? "Under review" : paymentStatusMessage(row.payment,p.clock)}</span></div>
          <p className="muted small">{when(row.payment.initiated_at)} · Meter {p.meters.find(meter => meter.id === row.payment.meter_id)?.meter_number ?? row.payment.meter_id}</p>
          <strong>{money(row.payment.amount, row.payment.currency)}</strong>

          {row.payment.checkout?.business_effect === "ADDITIONAL_AUTHORIZATION_REVIEW" && <p role="status">{row.payment.checkout.message}</p>}
          {row.kind === "PURCHASE" ? <p>{row.payment.checkout?.business_effect === "ADDITIONAL_AUTHORIZATION_REVIEW" ? "No additional energy allocated" : row.payment.status === "SETTLED" ? energy(row.payment.allocated_kwh) : row.payment.status === "FAILED" ? "No energy allocated" : "Energy pending confirmation"} · Purchase</p>
            : <p>{row.payment.status === "SETTLED" ? `Applied to debt ${money(row.payment.applied, row.payment.currency)} · no energy created` : "No debt reduction until settled"}</p>}
          <details className="info-disclosure"><summary>View receipt</summary><CopyReference value={row.payment.reference} />{row.payment.provider_receipt && <><InfoRow title="MTN transaction" value={row.payment.provider_receipt.transaction_id ?? "Pending"} /><p>MTN Sandbox Environment. No real money was deducted.</p></>}{row.payment.reconciliation_error && <CopyReference label="Support details" value={row.payment.reconciliation_error} />}
            {row.kind === "PURCHASE" && row.payment.status === "SETTLED" && row.payment.allocation_id == null && <p>Token unavailable for this historical transaction.</p>}{row.kind === "PURCHASE" && row.payment.status === "SETTLED" && <EnergyTokenCard compact={web} client={p.client} owner={p.owner} allocationId={row.payment.allocation_id} />}
            {row.kind === "LOAN_REPAYMENT" && <><InfoRow title="Loan" value={row.payment.loan_id ?? "Unavailable"} /><InfoRow title="Applied" value={money(row.payment.applied, row.payment.currency)} /></>}
            {row.payment.checkout && <><CopyReference label="Related payment" value={row.payment.checkout.operation_reference} /><p>{row.payment.checkout.message}</p></>}
            {checkoutActions(row.payment)}
          </details>
        </article>)}
        {p.payments.some(row => row.environment !== paymentEnvironment) && <details className="panel info-disclosure"><summary>Earlier test-currency receipts</summary>{p.payments.filter(row => row.environment !== paymentEnvironment).map(paymentCard)}</details>}
        {!filteredActivity.length && <p className="muted">No transactions yet.</p>}
        <p className="muted small">Showing the latest 100 loans and payments, plus older active loans and pending payments. History counts are not account totals.</p>
        {activityPages > 1 && <div className="activity-pagination"><button className="secondary" disabled={currentPage <= 1} onClick={() => setActivityPage(currentPage - 1)}>Previous</button><span>Page {currentPage} of {activityPages}</span><button className="secondary" disabled={currentPage >= activityPages} onClick={() => setActivityPage(currentPage + 1)}>Next</button></div>}
      </> : null}</>}
    {p.view === "activity" && printing && <div className="statement-print">
      <h1>EnergyFlex transaction statement</h1><p>{p.environment} · {startDate || "All time"} to {endDate || "Now"}</p>
      <table><thead><tr><th>Date</th><th>Transaction</th><th>Meter</th><th>Amount / Energy</th><th>Status</th></tr></thead><tbody>
        {filteredActivity.map(row => row.kind === "LOAN" ? <tr key={row.id}><td>{when(row.date)}</td><td>Loan decision</td><td>{p.meters.find(meter => meter.id === row.loan.meter_id)?.meter_number ?? row.loan.meter_id}</td><td>{money(row.loan.principal, row.loan.currency)} · {energy(row.loan.allocated_kwh)}</td><td>{label(row.loan.status)}</td></tr>
          : <tr key={row.id}><td>{when(row.date)}</td><td>{row.kind === "PURCHASE" ? "Electricity purchase" : "Loan repayment"}</td><td>{p.meters.find(meter => meter.id === row.payment.meter_id)?.meter_number ?? row.payment.meter_id}</td><td>{money(row.payment.amount, row.payment.currency)} · {row.kind === "PURCHASE" ? energy(row.payment.allocated_kwh) : money(row.payment.applied, row.payment.currency)}</td><td>{paymentStatusMessage(row.payment,p.clock)}</td></tr>)}
      </tbody></table>
    </div>}

  </section>;
}
