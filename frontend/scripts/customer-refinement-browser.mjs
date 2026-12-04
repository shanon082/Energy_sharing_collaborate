// Actual protected Next routes, synthetic API only. No live account or transactions.
import assert from 'node:assert/strict';
import {mkdir,writeFile} from 'node:fs/promises';
import {pathToFileURL} from 'node:url';
const {chromium}=await import(pathToFileURL(process.env.PLAYWRIGHT_MODULE||'/tmp/gpawa-browser/node_modules/playwright/index.mjs'));
const base='http://localhost:3100',directory=new URL('../../docs/review/customer-refinement/after/',import.meta.url).pathname;
await mkdir(directory,{recursive:true});
const control=async body=>(await fetch('http://127.0.0.1:19081/__fixture__',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})).json();
const browser=await chromium.launch({headless:true,args:['--no-sandbox']});
const context=await browser.newContext({viewport:{width:1440,height:1000},permissions:['clipboard-read','clipboard-write']});
await context.addCookies([{name:'Authentication',value:'synthetic-browser-fixture-only',url:base,httpOnly:true}]);
const page=await context.newPage();page.setDefaultTimeout(45000);const errors=[];page.on('pageerror',e=>errors.push(e.message));
await page.route('**/*',r=>['localhost','127.0.0.1'].includes(new URL(r.request().url()).hostname)?r.continue():r.abort());
const go=async(path='')=>{await page.goto(base+'/dashboard/'+path,{waitUntil:'domcontentloaded'});const select=page.getByRole('combobox',{name:'Selected meter',exact:true});if(path!=='myaccount/')await select.selectOption('11');await page.waitForTimeout(400);};
const shot=async name=>{await page.evaluate(()=>scrollTo(0,0));assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'Overflow: '+name);await page.screenshot({path:directory+'web-'+name+'.png',fullPage:true});};
const review=()=>page.getByRole('button',{name:'Review terms',exact:true});
const ready=()=>page.waitForFunction(()=>[...document.querySelectorAll('button')].some(b=>b.textContent==='Review terms'&&!b.disabled));
const results=[];
try {
 await control({reset:true});
 for(const [name,path] of [['home',''],['purchase','buy-units/'],['apply','request-loan/'],['loans','loans/'],['meter','my-meters/'],['activity','transactions/'],['account','myaccount/']]){
  await go(path);await page.waitForTimeout(500);assert.equal(await page.getByText('Test mode · No real money',{exact:true}).count(),1);
  for(const [size,width,height] of [['desktop',1440,1000],['tablet',834,1112],['phone',390,844],['small',320,740]]){await page.setViewportSize({width,height});await shot(name+'-'+size);}
 }
 results.push('Seven customer screens at 320, 390, 834 and 1440 pixels; visible test indicator and no horizontal overflow.');
 await page.setViewportSize({width:390,height:844});await control({reset:true,empty:true});await go('buy-units/');await ready();await page.getByLabel('Amount (UGX)',{exact:true}).fill('10000');await review().click();await page.getByRole('heading',{name:'Review your purchase'}).waitFor();
 assert.match(await page.locator('.payment-disclosure').innerText(),/EUR 1.00/);await page.getByLabel('Sandbox test scenario').selectOption('46733123454');assert.equal(await page.getByRole('button',{name:'Confirm purchase',exact:true}).isDisabled(),true);
 await page.getByLabel('I accept these test terms.').check();await shot('purchase-review');await page.getByRole('button',{name:'Confirm purchase',exact:true}).dblclick();await page.getByRole('complementary',{name:'Pending payment status'}).waitFor();await page.getByLabel('Amount (UGX)',{exact:true}).waitFor();await shot('pending-form');
 assert.equal((await control({})).stats.initiations,1);await control({expirePending:true});await page.getByRole('button',{name:'Refresh account',exact:true}).click();await page.locator('.checkout-retry').waitFor();await shot('expired-pending');assert.equal(await page.locator('.checkout-retry button').isDisabled(),true);
 await page.locator('.checkout-retry input').check();await page.locator('.checkout-retry button').dblclick();await page.waitForFunction(()=>document.querySelectorAll('.payment-card').length===2);assert.equal((await control({})).stats.initiations,2);
 await page.reload();await page.getByRole('combobox',{name:'Selected meter',exact:true}).selectOption('11');assert.equal((await control({})).stats.initiations,2);
 await control({confirmPayments:true});await page.getByRole('textbox',{name:'15-digit electricity token'}).waitFor();await page.getByText(/Additional successful test authorization/).first().waitFor();assert.equal((await control({})).stats.completions,1);assert.equal(await page.getByRole('textbox',{name:'15-digit electricity token'}).count(),1);await shot('settled-token');
 await page.getByRole('button',{name:'Copy Token',exact:true}).click();assert.match(await page.evaluate(()=>navigator.clipboard.readText()),/^\d{15}$/);
 await go('transactions/');await page.getByText('View receipt',{exact:true}).first().click();await page.getByRole('button',{name:'Copy reference',exact:true}).first().click();assert.match(await page.evaluate(()=>navigator.clipboard.readText()),/^[a-f0-9-]{36}$/);assert.match(await page.locator('main').innerText(),/EUR 1.00/);await shot('receipt-details');
 results.push('UGX purchase, EUR disclosure, consent, duplicate-click protection, expired recovery, one token after two test authorizations, token/reference copy.');
 await control({reset:true,empty:true});await go('request-loan/');await ready();await page.getByLabel('Amount (UGX)',{exact:true}).fill('10000');await review().click();await page.getByRole('heading',{name:'Review loan terms'}).waitFor();
 for(const term of ['Loan principal','Interest','Fee','Due date','Total due'])assert.match(await page.locator('.quote-summary').innerText(),new RegExp(term));await shot('loan-terms');await page.getByLabel('I accept these test terms.').check();await page.getByRole('button',{name:'Continue',exact:true}).click();await page.getByRole('button',{name:'Submit application',exact:true}).click();await page.getByRole('button',{name:'Make a repayment',exact:true}).waitFor();
 for(const amount of ['4000','6500']){await page.getByRole('button',{name:'Make a repayment',exact:true}).click();if(amount==='6500')await page.getByRole('button',{name:'Pay full balance'}).click();else await page.getByLabel('Repayment amount (UGX)').fill(amount);
  await page.getByRole('button',{name:'Review repayment',exact:true}).click();await page.getByLabel('Sandbox test scenario').selectOption('46733123454');await page.getByLabel('I accept these test repayment terms and request a new repayment.').check();await shot('repay-'+amount);await control({confirmPayments:true});await page.getByRole('button',{name:'Confirm repayment',exact:true}).click();await page.waitForFunction(expected=>document.querySelector('.loan-balance')?.textContent.includes(expected),amount==='4000'?'6,500':'UGX 0');}
 await control({reset:true,empty:true});await go('request-loan/');await page.getByRole('combobox',{name:'Selected meter',exact:true}).selectOption('12');await page.getByText(/minimum of 80%/).first().waitFor();assert.equal(await review().isDisabled(),true);await shot('loan-ineligible');
 results.push('Eligible and ineligible loan; principal, interest, fee, total, due date and consent; partial and full repayment.');
 await control({staleReading:true,longReading:true});await go('my-meters/');await page.getByText(/Offline or delayed/).waitFor();await page.getByText('Reading details',{exact:true}).click();assert.match(await page.locator('.measured-consumption').innerText(),/Physical relay contact is unconfirmed/);await shot('meter-stale-long-credit');
 await control({missingReading:true});await page.getByRole('button',{name:'Refresh account'}).click();await page.waitForFunction(()=>[...document.querySelectorAll('.measured-consumption dd')].every(e=>e.textContent==='Unavailable'));assert.doesNotMatch(await page.locator('.measured-consumption').innerText(),/0 kWh|0 W/);await shot('meter-unavailable');
 await control({reset:true,empty:true,summaryHang:true});await go('loans/');await page.getByText(/Loan summary unavailable.*timed out/).waitFor();assert.equal(await page.getByText('Loading loans…',{exact:true}).count(),0);await shot('slow-response');
 results.push('Offline reading timestamps, long exact credit, missing measurements remain unavailable, stalled summary ends loading.');
 await control({reset:true,historyEur:true});await go('transactions/');await page.getByText('Earlier test-currency receipts',{exact:true}).click();assert.match(await page.locator('main').innerText(),/EUR TEST 2/);await page.getByRole('button',{name:'Purchases',exact:true}).click();await shot('activity-filter');
 await go('myaccount/');await page.getByRole('button',{name:'Sign out',exact:true}).click();await page.waitForURL('**/auth/login/**');assert.equal((await context.cookies()).some(c=>c.name==='Authentication'),false);
 results.push('Historical EUR remains EUR; activity filters; logout clears auth cookie.');assert.deepEqual(errors,[]);
 await writeFile(directory+'web-results.json',JSON.stringify({scope:'Synthetic local fixture only',results,runtimeErrors:errors},null,2));console.log(results.join('\n'));
}catch(error){console.log((await page.locator("body").innerText()).slice(-6000));throw error;}finally{await browser.close();}
