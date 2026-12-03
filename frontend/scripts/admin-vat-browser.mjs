// Actual Next admin form, synthetic loopback API; backend maths tested separately.
import assert from 'node:assert/strict';
import {mkdir,writeFile} from 'node:fs/promises';
import {pathToFileURL} from 'node:url';
const {chromium}=await import(pathToFileURL(process.env.PLAYWRIGHT_MODULE||'/tmp/gpawa-browser/node_modules/playwright/index.mjs'));
const control=async(body)=>{const res=await fetch('http://127.0.0.1:19081/__fixture__',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});return res.json();};
await control({reset:true,adminVat:true});
const browser=await chromium.launch({headless:true,args:['--no-sandbox']});
const out=new URL('../../docs/review/admin-vat/web/',import.meta.url).pathname;await mkdir(out,{recursive:true});
const results=[],errors=[];
try{
 for(const width of [390,1440]){
  const ctx=await browser.newContext({viewport:{width,height:900}});
  await ctx.addCookies([{name:'Authentication',value:'synthetic-browser-fixture-only',url:'http://localhost:3100',httpOnly:true}]);
  const page=await ctx.newPage();page.setDefaultTimeout(180000);page.on('pageerror',e=>errors.push(e.message));
  await page.route('**/*',route=>['localhost','127.0.0.1'].includes(new URL(route.request().url()).hostname)?route.continue():route.abort());
  await page.goto('http://localhost:3100/admin/tariffs',{waitUntil:'domcontentloaded',timeout:180000});
  await page.getByRole('button',{name:'Edit VAT-QA',exact:true}).click();
  const field=page.getByLabel('VAT (%)',{exact:true});await field.waitFor();
  assert.equal(await field.inputValue(),width===390?'18.00':'20');
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  assert.ok(await page.getByRole('dialog').evaluate(el=>el.scrollWidth<=el.clientWidth+1));
  for(const invalid of ['', '-1', '101']){
   await field.fill(invalid);await page.getByRole('button',{name:'Update Tariff',exact:true}).click();
   assert.equal((await control({})).stats.vatUpdates?.length||0,width===390?0:1);
  }
  const value=width===390?'20':'0';await field.fill(value);
  await page.getByRole('button',{name:'Update Tariff',exact:true}).click();await page.getByRole('dialog').waitFor({state:'detached'});
  assert.equal((await control({})).stats.vatUpdates.at(-1),Number(value));
  await page.getByRole('cell',{name:value+'%',exact:true}).waitFor();
  await page.reload({waitUntil:'domcontentloaded'});await page.getByRole('button',{name:'Edit VAT-QA',exact:true}).click();
  assert.equal(await field.inputValue(),value);await field.evaluate(el=>el.scrollIntoView({block:'center'}));await page.screenshot({path:out+width+'-editor.png'});results.push({width,savedVAT:value,invalidBlocked:true,persistedOnReload:true,noHorizontalOverflow:true});await ctx.close();
 }
 assert.deepEqual(errors,[]);await writeFile(out+'results.json',JSON.stringify({scope:'Actual Next admin form with synthetic API; no hosted edits',results,errors},null,2));console.log(JSON.stringify(results));
}finally{await browser.close();}
