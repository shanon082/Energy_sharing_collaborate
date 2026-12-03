// Local authenticated Next routes; Django calculations exported from synthetic tests.
import assert from 'node:assert/strict';
import {readFile,mkdir,writeFile} from 'node:fs/promises';
import {pathToFileURL} from 'node:url';
const {chromium}=await import(pathToFileURL(process.env.PLAYWRIGHT_MODULE||'/tmp/gpawa-browser/node_modules/playwright/index.mjs'));
const fixture=JSON.parse(await readFile(new URL('../../docs/review/tariff-parity/backend-quotes.json',import.meta.url)));
await fetch('http://127.0.0.1:19081/__fixture__',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({reset:true,empty:true,tariffParity:true})});
const browser=await chromium.launch({headless:true,args:['--no-sandbox']});const context=await browser.newContext({viewport:{width:390,height:844}});
await context.addCookies([{name:'Authentication',value:'synthetic-browser-fixture-only',url:'http://localhost:3100',httpOnly:true}]);
const page=await context.newPage(),errors=[],results=[];page.setDefaultTimeout(120000);page.on('pageerror',e=>errors.push(e.message));
await page.route('**/*',route=>['localhost','127.0.0.1'].includes(new URL(route.request().url()).hostname)?route.continue():route.abort());
const directory=new URL('../../docs/review/tariff-parity/web/',import.meta.url).pathname;await mkdir(directory,{recursive:true});
try{
 for(const row of fixture.rows){for(const purpose of ['PURCHASE','LOAN']){
  await page.goto('http://localhost:3100/dashboard/'+(purpose==='PURCHASE'?'buy-units/':'request-loan/'),{waitUntil:'domcontentloaded',timeout:120000});
  await page.getByRole('combobox',{name:'Selected meter',exact:true}).selectOption('11');
  await page.getByLabel('Amount (UGX)',{exact:true}).fill(row.amount);await page.getByRole('button',{name:'Review terms',exact:true}).click();
  await page.getByRole('heading',{name:purpose==='PURCHASE'?'Review your purchase':'Review loan terms'}).waitFor();
  const terms=row[purpose==='PURCHASE'?'purchase':'loan'];
  assert.ok((await page.locator('.quote-summary').innerText()).includes(Number(terms.energy_kwh).toFixed(2)+' kWh'));
  await page.getByText('Pricing details',{exact:true}).click();
  for(const value of [terms.pricing.breakdown.energy_cost,terms.pricing.breakdown.service_charge,terms.pricing.breakdown.vat,terms.pricing.breakdown.total])assert.ok((await page.locator('.tariff-details').innerText()).includes('UGX '+value));
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  await page.screenshot({path:directory+purpose+'-'+row.amount+'.png',fullPage:true});results.push({purpose,amount:row.amount,energy:terms.energy_kwh,billed:terms.billed,residual:terms.residual});
 }}assert.deepEqual(errors,[]);await writeFile(directory+'results.json',JSON.stringify({scope:'Synthetic Django-exported quotes, displayed by actual Next client; no submissions',results,errors},null,2));console.log('Six web purchase/loan displays match authoritative backend tariff outputs.');
}catch(error){console.log((await page.locator("body").innerText()).slice(-6000));throw error;}finally{await browser.close();}
