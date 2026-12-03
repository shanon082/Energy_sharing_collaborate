// Layout stress with synthetic API responses. No hosted requests or submissions.
import assert from 'node:assert/strict';
import {randomUUID} from 'node:crypto';
import {writeFile} from 'node:fs/promises';
import {pathToFileURL} from 'node:url';
const {chromium}=await import(pathToFileURL(process.env.PLAYWRIGHT_MODULE||'/tmp/gpawa-browser/node_modules/playwright/index.mjs'));
await fetch('http://127.0.0.1:19081/__fixture__',{method:'POST',headers:{'Content-Type':'application/json'},body:'{"reset":true}'});
const b=await chromium.launch({headless:true,args:['--no-sandbox']});const c=await b.newContext({viewport:{width:320,height:740}});
await c.addCookies([{name:'Authentication',value:'synthetic-browser-fixture-only',url:'http://localhost:3100',httpOnly:true}]);
const page=await c.newPage(),errors=[];page.on('pageerror',e=>errors.push(e.message));
const number='0000000000000000000000000000000000000000000000000011';
await page.route('**/*',async route=>{
 const u=new URL(route.request().url());if(!['localhost','127.0.0.1'].includes(u.hostname))return route.abort();
 if(!u.pathname.includes('/api/'))return route.continue();
 const response=await route.fetch();let data;try{data=await response.json();}catch{return route.fulfill({response});}
 if(u.pathname.includes('mobile-onboarding'))data.meters=data.meters.map(m=>m.id===11?{...m,meter_number:number,label:'Long meter identifier fixture'}:m);
 if(data.meter?.id===11)data.meter={...data.meter,meter_number:number};
 if(u.pathname.includes('sandbox/summary')){data.outstanding='999999999999.123456';data.applied_repayments='999999999999.123456';}
 if(/sandbox\/payments\/?$/.test(u.pathname)){const row=data.payments[0];data.payments=Array.from({length:23},(_,i)=>({...row,reference:randomUUID(),initiated_at:row.initiated_at}));data.pending=[];}
 return route.fulfill({response,json:data});
});
const directory=new URL('../../docs/review/customer-refinement/after/',import.meta.url).pathname;
const shot=async name=>{assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),name+' overflow');await page.screenshot({path:directory+'web-stress-'+name+'.png',fullPage:true});};
try{
 await page.goto('http://localhost:3100/dashboard');await page.getByRole('combobox',{name:'Selected meter',exact:true}).selectOption('11');await page.waitForFunction(()=>document.querySelector('[data-testid=outstanding-summary]')?.textContent.includes('999,999,999,999'));await shot('long-values');
 await page.goto('http://localhost:3100/dashboard/my-meters/');await page.getByRole('combobox',{name:'Selected meter',exact:true}).selectOption('11');await page.getByRole('heading',{name:'Device readings'}).waitFor();await shot('long-meter');
 await page.goto('http://localhost:3100/dashboard/transactions/');await page.getByRole('button',{name:'Next',exact:true}).waitFor();assert.equal(await page.locator('.transaction-card').count(),10);await page.getByRole('button',{name:'Next',exact:true}).click();await page.getByText('Page 2 of 3',{exact:true}).waitFor();await shot('pagination');await page.getByRole('button',{name:'Reset filters'}).click();await page.getByText('Page 1 of 3',{exact:true}).waitFor();
 await page.goto('http://localhost:3100/dashboard/buy-units/');await page.getByRole('combobox',{name:'Selected meter',exact:true}).selectOption('11');await page.setViewportSize({width:390,height:380});await page.getByLabel('Amount (UGX)',{exact:true}).fill('999999999999999999999999999');await shot('keyboard');const input=page.getByLabel('Amount (UGX)',{exact:true});await input.focus();await input.scrollIntoViewIfNeeded();assert.ok(await input.evaluate(e=>e.getBoundingClientRect().bottom<=innerHeight));
 await page.keyboard.press('Tab');assert.ok(await page.evaluate(()=>document.activeElement!==document.body));
 assert.deepEqual(errors,[]);await writeFile(directory+'web-stress-results.json',JSON.stringify({widths:[320,390],checks:['Long financial amounts','52-digit historical meter number','23 receipts with next/reset pagination','Keyboard-sized viewport with long amount and visible focused input','No horizontal overflow or browser runtime errors'],errors},null,2));console.log('Five responsive stress checks passed.');
}catch(error){console.log((await page.locator("body").innerText()).slice(-8000));throw error;}finally{await b.close();}
