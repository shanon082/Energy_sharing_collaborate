// Browser-only integration checks. All APIs are intercepted; nothing reaches Django.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {measuredReading} from '../../frontend/tests/fixtures/measured-reading.mjs';
import { randomUUID, createHash } from 'node:crypto';
import { mkdir } from 'node:fs/promises';
const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || 'playwright');
const base = process.env.MOBILE_UI_URL || 'http://127.0.0.1:5173';
assert.ok(['127.0.0.1', 'localhost'].includes(new URL(base).hostname));
const browser = await chromium.launch({ headless: true });
const shots = process.env.MOBILE_UI_SCREENSHOTS;
if (shots) await mkdir(shots, { recursive: true });
const user = { id: 9001, email: 'ui@example.invalid', first_name: 'UI', last_name: 'Test', user_role: 'CLIENT', email_verified: true };
const policy = { id: 'DEMO-UGX-v1', currency: 'UGX', environment: 'UGX_DEMO', minimum: '1000', maximum: '50000', starter_limit: '5000',
  interest_percent: '5', fee: '0', rate_per_kwh: null, pricing_source: 'CONFIGURED_DOMESTIC_TARIFF', due_days: 7, penalty_percent: '0', rounding: 'Synthetic fixed test terms',
  purchase_per_point: '10000', purchase_score_cap: 10, score_threshold: 80 };
const meter = id => ({ id, meter_number: `00000${id}`, label: `Meter ${id}`, architecture: 'AMI', status: 'ACTIVE',
  sandbox_inventory: true, ownership_provenance: 'SELF_DECLARED', enrolled_at: new Date().toISOString(), hardware_connection: 'PENDING' });
let checks = 0;
async function scenario(name, run, initial = {}) {
  if (process.env.UI_SCENARIO_FILTER && !name.includes(process.env.UI_SCENARIO_FILTER)) return;
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true });
  const page = await context.newPage(); page.setDefaultTimeout(45000);
  const errors = []; const calls = []; const quotes = new Map();
  const s = { meters: [meter(7)], loans: [], payments: [], balance: '0.00', assessment: 'READY', score: 85,
    settle: false, mutations: true, capabilitiesFail: false, delayQuote: 0, expiredQuote: false, loseInitiation: false,
    failedProfile: false, rejectSmallQuote: false, tariffAvailable: true, tariffRevision: 'tariff-1', meterScores: {}, assessmentDelay: {}, ...initial };
  page.on('pageerror', e => errors.push(e.stack ?? e.message));
  const assessment = (meterId = s.meters[0]?.id ?? null) => {
    const score = s.meterScores[meterId] ?? s.score;
    const ready = meterId !== null && s.assessment === 'READY';
    return { owner_id: user.id, meter_id: meterId, minimum_score: 80, assessment_id: meterId, evidence_updated_at: '2026-10-15T00:00:00Z',
      eligible: ready && score >= 80 && !s.loans.some(l => l.status === 'DISBURSED' && l.environment === 'UGX_DEMO'),
      reason: !ready ? 'Assessment pending. Add your meter.' : score < 80 ? `This meter’s credit score is ${score}%. A minimum of 80% is required to apply for a loan.` : 'Stored synthetic assessment.',
      score: ready ? score : null, profile_score: ready ? score : null, starter: false,
      assessment_status: ready ? 'READY' : 'PENDING', input_source: 'SIMULATED_ACCOUNT_INFORMATION', provider: 'SIMULATED_ACCOUNT_V1',
      currency: 'UGX', environment: 'UGX_DEMO', maximum: ready ? score >= 90 ? '50000' : score >= 85 ? '37500' : score >= 80 ? '25000' : '12500' : null,
      factors: ready ? { payment_history: 92, energy_consumption: 71, financial_capacity: 92 } : null,
      categories: { payment_history: 'GOOD', energy_consumption: 'MODERATE', financial_capacity: 'STRONG' },
      purchase_points: 0, qualifying_billed_test: '0', assessed_at: ready ? '2026-10-15T00:00:00Z' : null, scoring_policy_version: 'DEMO-METER-SCORE-v2', policy_id: policy.id };
  };
  const reply = (route, body, status = 200) => route.fulfill({ status, contentType: 'application/json',
    headers: { 'access-control-allow-origin': new URL(base).origin, 'access-control-allow-headers': 'authorization,content-type',
      'access-control-allow-methods': 'GET,POST,PATCH,OPTIONS' }, body: JSON.stringify(body) });
  await context.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url()), path = url.pathname;
    if (!path.startsWith('/api/v1/')) {
      if (s.nativeBack && path.endsWith('/@capacitor_core.js')) {
        const response = await route.fetch();
        return route.fulfill({ response, body: (await response.text()) + '\nCapacitor.isNativePlatform = () => true;\n' });
      }
      if (s.nativeBack && path.endsWith('/@capacitor_app.js')) return route.fulfill({ contentType: 'application/javascript', body: `
        globalThis.__testNativeEvents = new Map(); globalThis.__testMinimized = 0;
        export const App = { addListener: async (name, callback) => {
          const events = globalThis.__testNativeEvents.get(name) || new Set(); events.add(callback);
          globalThis.__testNativeEvents.set(name, events);
          return { remove: async () => events.delete(callback) };
        }, minimizeApp: async () => { globalThis.__testMinimized++; } };
      ` });
      if (url.origin === new URL(base).origin) return route.continue();
      return route.abort();
    }
    if (request.method() === 'OPTIONS') return reply(route, {});
    const input = request.method() === 'POST' || request.method() === 'PATCH' ? request.postDataJSON() : {};
    calls.push({ path, method: request.method(), input });
    if (path.endsWith('auth/login/')) return reply(route, { access: 'ui-test-access', refresh: 'ui-test-refresh', user });
    if (path.endsWith('auth/mobile-account/')) return reply(route, user);
    if (path.endsWith('auth/mobile-logout/')) return route.fulfill({ status: 204 });
    if (path.endsWith('features/')) {
      if (s.capabilitiesFail) return route.abort();
      return reply(route, { features: { peer_sharing: false, meter_transfers: false, third_party_repayment: false, ussd: false,
        wallet_deposits: false, wallet_withdrawals: false, external_crb: false }, mobile_actions: { purchase: false, repayment: false },
        sandbox: { enabled: true, provider: 'LOCAL_DEMO', currency: 'UGX', environment: 'UGX_DEMO', physical_delivery: false,
          loans: s.mutations, purchases: s.mutations, repayments: s.mutations } });
    }
    if (path.endsWith('meter/mobile-onboarding/')) return reply(route, { meters: s.meters, requests: [], sandbox_self_enrollment: true });
    if (path.endsWith('meter/sandbox-meter-enrollment/')) {
      assert.deepEqual(Object.keys(input), ['meter_no']);
      const linked = { ...meter(24), meter_number: input.meter_no };
      s.meters = [linked]; s.assessment = 'READY';
      return reply(route, { success: true, status: 'SELF_DECLARED', meter: linked,
        message: 'Meter linked for prototype testing. Ownership and live readings are not verified with the electricity provider.' }, 201);
    }
    if (path.includes('/measured-consumption/')) { const selected=s.meters.find(m=>path.includes('/'+m.id+'/')); return reply(route,measuredReading(selected,url.searchParams.get('environment'),Number(url.searchParams.get('days')),{stale:s.staleReading,missing:s.missingReading,long:s.longReading})); }
    if (path.endsWith('meter/energy-tokens/')) return reply(route,{tokens:[]});
    if (/meter\/mobile-meters\/\d+\/$/.test(path)) {
      const selected = s.meters.find(m => m.id === Number(path.split('/').at(-2)));
      if (!selected) return reply(route, { detail: 'Not found.' }, 404);
      return reply(route, { meter: selected, unit: 'kWh', quantum_kwh: '0.01', available_kwh: s.balance,
        pending_kwh: '0.00', confirmed_kwh: '0.00', last_meter_contact: null,
        delivery_environment: 'UNAVAILABLE', contact_source: 'UNAVAILABLE', contact_status: 'UNAVAILABLE',
        meter_reported_remaining_wh: null, reported_relay_state: null });
    }
    if (path.endsWith('meter/mobile-consumption/')) {
      const selected = s.meters.find(m => m.id === Number(url.searchParams.get('meter_id')));
      return reply(route, { meter: selected, meter_no: selected?.meter_number, daily_usage: [], simulator_telemetry: [], consumer_attribution_available: false });
    }
    if (path.endsWith('loans/mobile-overview/')) return reply(route, { loans: [] });
    if (path.endsWith('sandbox/assessment/') && url.searchParams.get('purpose')==='PURCHASE') return reply(route,{policy,purchase_policy:policy,pricing:{available:true,message:''}});
    if (path.endsWith('sandbox/assessment/')) {
      const id = url.searchParams.has('meter_id') ? Number(url.searchParams.get('meter_id')) : null;
      const value = assessment(id);
      if (s.assessmentDelay[id]) await new Promise(resolve => setTimeout(resolve, s.assessmentDelay[id]));
      return reply(route, { assessment: value, policy, pricing: { available: s.tariffAvailable, message: s.tariffAvailable ? '' : 'Tariff unavailable', revision: s.tariffRevision } });
    }
    if (path.endsWith('sandbox/quotes/')) {
      if (s.rejectSmallQuote && Number(input.amount) < 4000) return reply(route, { message: 'This amount yields less than 10 Wh under the configured tariff.' }, 400);
      assert.deepEqual(Object.keys(input).sort(), ['amount','meter_id','purpose']);
      const amount = BigInt(input.amount), interest = input.purpose === 'LOAN' ? amount * 5n / 100n : 0n;
      const terms = { policy, owner_id: user.id, meter_id: input.meter_id, purpose: input.purpose, amount: String(amount),
        energy_kwh: `${amount / 1000n}.00`, billed: String(amount), residual: '0', interest: String(interest), fee: '0',
        total_due: input.purpose === 'LOAN' ? String(amount + interest) : '0', due_at:new Date(Date.now()+604800000).toISOString(), assessment: assessment(input.meter_id), pricing: { inputs_hash: 'b'.repeat(64), inputs: { version: 'SYNTHETIC-BILLING-v1', month: '2026-10', scope: 'OWNER_MONTH', vat_rate: '0', tariff: { id: 1, code: 'SYNTHETIC', name: 'Mock configured tariff' }, monthly_purchased_kwh: '0' }, breakdown: { energy_cost: String(amount), service_charge: '0', subtotal: String(amount), vat: '0', total: String(amount), lifeline_applied: false } } };
      const q = { id: randomUUID(), terms_hash: createHash('sha256').update(JSON.stringify(terms)).digest('hex'), terms,
        expires_at: new Date(Date.now() + (s.expiredQuote ? -1000 : 900000)).toISOString() };
      if(s.tariffParity){
        const fixture=JSON.parse(readFileSync(new URL('../../docs/review/tariff-parity/backend-quotes.json',import.meta.url)));
        const row=fixture.rows.find(row=>row.amount===input.amount);
        q.terms={...row[input.purpose==='LOAN'?'loan':'purchase'],owner_id:user.id,meter_id:input.meter_id,policy};
      }
      quotes.set(q.id, q);
      if (s.delayQuote) await new Promise(resolve => setTimeout(resolve, s.delayQuote));
      return reply(route, q, 201);
    }
    if (path.endsWith('sandbox/loans/')) {
      if (request.method() === 'GET') return reply(route, { loans: s.loans });
      assert.equal(input.accept_test_terms, true); assert.equal(typeof input.client_request_id, 'string');
      const q = quotes.get(input.quote_id); assert.equal(input.terms_hash, q.terms_hash);
      assert.equal(Object.keys(input).includes('score'), false);
      const approved = (s.meterScores[q.terms.meter_id] ?? s.score) >= 80;
      const loan = { id: randomUUID(), client_request_id: input.client_request_id, meter_id: q.terms.meter_id,
        status: approved ? 'DISBURSED' : 'REJECTED', reason: approved ? 'Approved under the test policy.' : 'Demo score is below the test threshold.',
        currency: 'UGX', environment: 'UGX_DEMO', principal: q.terms.amount, total_due: approved ? q.terms.total_due : '0',
        outstanding: approved ? q.terms.total_due : '0', due_at: new Date(Date.now()+604800000).toISOString(), closed_at: null,
        allocation_id: approved ? 1 : null, allocated_kwh: approved ? q.terms.energy_kwh : null, terms: q.terms, assessment: assessment() };
      s.loans.unshift(loan); if (approved) s.balance = q.terms.energy_kwh;
      return reply(route, { loan }, 201);
    }
    if (path.endsWith('sandbox/payments/')) {
      if (request.method() === 'GET') return reply(route, { payments: s.payments, pending: s.payments.filter(p => p.status === 'PENDING') });
      assert.equal(input.accept_test_terms, true); assert.equal('pin' in input, false); assert.equal('msisdn' in input, false);
      const q = input.purpose === 'PURCHASE' ? quotes.get(input.quote_id) : null;
      if (q) assert.equal(input.terms_hash, q.terms_hash);
      const loan = s.loans.find(l => l.id === input.loan_id);
      const p = { reference: randomUUID(), client_request_id: input.client_request_id, purpose: input.purpose, status: 'PENDING',
        provider: 'LOCAL_DEMO', currency: 'UGX', environment: 'UGX_DEMO', amount: q?.terms.amount ?? input.amount,
        meter_id: q?.terms.meter_id ?? loan.meter_id, loan_id: loan?.id ?? null, initiated_at: new Date().toISOString(),
        demo_eligible_at: new Date(Date.now()+5000).toISOString(), server_time: new Date().toISOString(), settled_at: null,
        billed: null, residual: null, applied: null, excess: null, allocated_kwh: null, submission_state: 'DEMO_PENDING',
        reconciliation_error: '', next_check_at: new Date(Date.now()+5000).toISOString() };
      s.payments.unshift(p);
      if (s.loseInitiation) return route.abort();
      return reply(route, { payment: p }, 202);
    }
    if (/sandbox\/payments\/[0-9a-f-]+\/$/.test(path)) {
      const p = s.payments.find(x => x.reference === path.split('/').at(-2));
      assert.ok(p);
      if (request.method() === 'POST' && s.settle && Date.now() >= Date.parse(p.demo_eligible_at) && p.status === 'PENDING') {
        p.status = 'SETTLED'; p.settled_at = new Date().toISOString(); p.submission_state = 'DEMO_SETTLED';
        if (p.purpose === 'PURCHASE') { p.billed = p.amount; p.residual = '0'; p.allocated_kwh = `${BigInt(p.amount)/1000n}.00`; s.balance = p.allocated_kwh; }
        else { const loan = s.loans.find(l => l.id === p.loan_id); p.applied = p.amount; p.excess = '0'; loan.outstanding = String(BigInt(loan.outstanding)-BigInt(p.amount));
          if (loan.outstanding === '0') { loan.status = 'COMPLETED'; loan.closed_at = p.settled_at; } }
      }
      return reply(route, { payment: { ...p, server_time: new Date().toISOString() } });
    }
    if (/sandbox\/payment-recovery\//.test(path)) return reply(route, { payment: s.payments.find(p => p.client_request_id === path.split('/').at(-2)) ?? null });
    if (/sandbox\/loan-recovery\//.test(path)) return reply(route, { loan: s.loans.find(p => p.client_request_id === path.split('/').at(-2)) ?? null });
    if (path.endsWith('auth/mobile-account-details/')) {
      if (s.failedProfile) return route.abort();
      return reply(route, { details_available: true, values: { account_number: 'TEST-9001', address: input.address ?? null,
        energy_preference: null, payment_method: null }, choices: { energy_preference: [], payment_method: [] } });
    }
    if (path.endsWith('meter/mobile-notifications/')) return reply(route, { notifications: [], unread_count: 0, pagination: { has_more: false, next_before_id: null } });
    if (path.endsWith('transactions/mobile-receipts/')) return reply(route, { receipts: [], pagination: { has_more: false, next_before_id: null } });
    if (path.endsWith('transactions/mobile-history/')) return reply(route, { transactions: [], pagination: { has_more: false, next_before_id: null } });
    if (/mobile-deliveries/.test(path)) { const selected = s.meters.find(m => m.id === Number(url.searchParams.get('meter_id')));
      return reply(route, { meter: selected, meter_no: selected.meter_number, deliveries: [], pagination: { has_more: false, next_before_id: null } }); }
    throw new Error(`Unhandled mocked API: ${request.method()} ${path}`);
  });
  const tab = name => page.getByRole('navigation', { name: 'Main navigation' }).getByRole('button', { name, exact: true }).click();
  const login = async () => {
    await page.goto(base,{waitUntil:"domcontentloaded"}); await page.getByRole('button', { name: /Already have an account/ }).click();
    await page.getByLabel('Email address').fill(user.email); await page.locator('input[autocomplete="current-password"]').fill('isolated-test-only');
    await page.locator('form button[type="submit"]').click(); await page.getByRole('heading', { name: 'Hello, UI', exact: true }).waitFor();
    await page.waitForTimeout(500);
    await page.waitForTimeout(1000);
  };
  const layout = async label => {
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false, `${label}: no horizontal overflow`);
    if (shots) await page.screenshot({ path: `${shots}/${name}-${label}.png`, fullPage: true });
  };
  try {
    await login(); await run({ page, s, calls, tab, login, layout });
    assert.deepEqual(errors, [], `${name}: no browser runtime errors`);
    assert.equal(calls.some(c => /share|ussd|wallet|transfer|mobile-profile/.test(c.path)), false);
    console.log(`PASS ${name}`); checks++;
  } catch(error) { console.log((await page.locator("body").innerText()).slice(-6000)); throw error; } finally { await context.close(); }
}
const before=process.env.UI_BEFORE==='1';
const review=page=>page.getByRole('button',{name:/^Review terms/});
try {
 await scenario('screens',async({page,tab,layout})=>{
  for(const width of [320,390,768]) {await page.setViewportSize({width,height:844});
   for(const name of ['Home','Meters','Loans','Buy Units','Account']) {await tab(name);await page.waitForTimeout(250);await layout(`${name}-${width}`);}
  }
  await page.setViewportSize({width:390,height:844});await tab('Loans');await page.getByRole('button',{name:'Apply for Loan',exact:true}).first().click();await layout('apply');
  await tab('Account');await page.getByRole('button',{name:/Activity & receipts/}).click();await layout('activity');
  await tab('Buy Units');await page.setViewportSize({width:390,height:380});await page.getByLabel('Amount (UGX)',{exact:true}).focus();await layout('keyboard');
  if(!before){
await page.getByLabel('Amount (UGX)',{exact:true}).fill('10000');await review(page).click();await page.getByRole('heading',{name:'Review your purchase'}).waitFor();await layout('keyboard-review');}
  await tab('Account');await page.getByRole('button',{name:'Log out',exact:true}).click();await page.getByRole('heading',{name:'Your power. Your possibilities.'}).waitFor();
 });
 if(!before){
 await scenario('tariff-parity',async({page,tab,layout})=>{
  const fixture=JSON.parse(readFileSync(new URL('../../docs/review/tariff-parity/backend-quotes.json',import.meta.url)));
  for(const row of fixture.rows){
   for(const purpose of ['PURCHASE','LOAN']){
    await tab(purpose==='PURCHASE'?'Buy Units':'Loans');
    if(purpose==='LOAN')await page.getByRole('button',{name:'Apply for Loan',exact:true}).first().click();
    if(await page.getByRole('button',{name:'Edit amount',exact:true}).count())await page.getByRole('button',{name:'Edit amount',exact:true}).click();
    await page.getByLabel('Amount (UGX)',{exact:true}).fill(row.amount);await review(page).click();
    await page.getByRole('heading',{name:purpose==='PURCHASE'?'Review your purchase':'Review loan terms'}).waitFor();
    const terms=row[purpose==='PURCHASE'?'purchase':'loan'];
    assert.match(await page.locator('.quote-summary').innerText(),new RegExp(terms.energy_kwh.replace('.','\\.')+' kWh'));
    await page.getByText('Pricing details',{exact:true}).click();
    for(const value of [terms.pricing.breakdown.energy_cost,terms.pricing.breakdown.service_charge,terms.pricing.breakdown.vat,terms.pricing.breakdown.total])assert.ok((await page.locator('.tariff-details').innerText()).includes('UGX '+value));
    await layout(purpose+'-'+row.amount);
   }
  }
 },{tariffParity:true});
 await scenario('loan-partial-full-repayment',async({page,s,calls,tab,layout})=>{
  await page.getByRole('button',{name:/^Apply for Loan/}).first().click();await page.getByLabel('Amount (UGX)',{exact:true}).fill('10000');await review(page).click();
  await page.getByRole('heading',{name:'Review loan terms'}).waitFor();assert.match(await page.locator('.quote-summary').innerText(),/Due date/);await layout('terms');
  assert.equal(await page.getByRole('button',{name:'Continue',exact:true}).isDisabled(),true);
  await page.getByLabel('I accept these test terms.').check();await page.getByRole('button',{name:'Continue',exact:true}).click();await page.getByRole('button',{name:'Submit application',exact:true}).dblclick();
  await page.getByRole('button',{name:'Make a repayment',exact:true}).waitFor();assert.equal(calls.filter(c=>c.method==='POST'&&c.path.endsWith('sandbox/loans/')).length,1);
  s.settle=true;
  for(const amount of ['3000','7500']){await page.getByRole('button',{name:'Make a repayment',exact:true}).click();
   if(amount==='7500'){await page.getByRole('button',{name:'Pay full balance'}).click();assert.equal(await page.getByLabel('Repayment amount (UGX)').inputValue(),'7500');}else await page.getByLabel('Repayment amount (UGX)').fill(amount);
   await page.getByRole('button',{name:'Review repayment',exact:true}).click();await layout(`repay-${amount}`);await page.getByLabel('I accept these test repayment terms and request a new repayment.').check();await page.getByRole('button',{name:'Confirm repayment',exact:true}).click();
   await page.waitForFunction(expected=>document.querySelector('.loan-balance')?.textContent.includes(expected),amount==='3000'?'7,500':'UGX 0');
  }assert.equal(s.loans[0].status,'COMPLETED');assert.equal(s.balance,'10.00');
 });
 await scenario('ineligible',async({page,calls,layout})=>{await page.getByRole('button',{name:/^Apply for Loan/}).first().click();await page.getByText(/credit score is 41%/).waitFor();assert.equal(await review(page).isDisabled(),true);await layout('restriction');assert.equal(calls.some(c=>c.method==='POST'&&c.path.endsWith('sandbox/loans/')),false);},{score:41});
 await scenario('pending-recovery',async({page,s,tab,calls,layout})=>{await tab('Buy Units');await review(page).click();await page.getByLabel('I accept these test terms.').check();await page.getByRole('button',{name:'Confirm purchase'}).dblclick();await page.getByRole('complementary',{name:'Current checkout'}).waitFor();
  await page.getByLabel('Amount (UGX)',{exact:true}).waitFor();await layout('pending-form');await page.waitForTimeout(5500);assert.equal(s.payments[0].status,'PENDING');assert.equal(calls.filter(c=>c.method==='POST'&&c.path.endsWith('sandbox/payments/')).length,1);
  await tab('Home');await tab('Buy Units');assert.equal(s.payments.length,1);s.settle=true;await page.getByRole('button',{name:'Check payment status'}).click();await page.getByText('Demo payment successful. No real money was deducted.').waitFor();await layout('settled');
 });
 await scenario('offline-readings-long-values',async({page,tab,layout})=>{await page.getByRole('region',{name:'Remaining device credit'}).waitFor();await layout('home');await tab('Meters');await page.getByText(/Offline or delayed/).waitFor();assert.match(await page.locator('.measured-consumption').innerText(),/Last update:/);await page.getByText('Reading details',{exact:true}).click();assert.match(await page.locator('.measured-consumption').innerText(),/Physical relay contact is unconfirmed/);await layout('meter');},{staleReading:true,longReading:true,meters:[{...meter(7),meter_number:'000000000000000000000000000000000007'}]});
 await scenario('missing-readings',async({page,tab,layout})=>{await tab('Meters');await page.getByText('Remaining device credit',{exact:true}).waitFor();assert.match(await page.locator('.measured-consumption').innerText(),/Unavailable/);assert.doesNotMatch(await page.locator('.measured-consumption').innerText(),/0 kWh|0 W/);await layout('unavailable');},{missingReading:true});
 }
 console.log(`${checks} customer refinement scenarios passed; fixture APIs only.`);
}finally{await browser.close();}
