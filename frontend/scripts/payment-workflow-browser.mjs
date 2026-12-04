// Real production Next routes and the exact Android web bundle; synthetic API only.
import assert from 'node:assert/strict';
import {mkdir,writeFile} from 'node:fs/promises';
import {pathToFileURL} from 'node:url';
const {chromium}=await import(pathToFileURL(process.env.PLAYWRIGHT_MODULE||'/tmp/gpawa-browser/node_modules/playwright/index.mjs'));
const directory=new URL('../../docs/review/currency-mapping/ui/',import.meta.url).pathname;await mkdir(directory,{recursive:true});
const control=async body=>(await fetch('http://127.0.0.1:19081/__fixture__',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})).json();
const browser=await chromium.launch({headless:true,args:['--no-sandbox']});
const results=[];
try{
 for(const surface of [{name:'web-small',width:320,mobile:false},{name:'web-tablet',width:768,mobile:false},{name:'web-phone',width:390,mobile:false},{name:'web-desktop',width:1440,mobile:false},{name:'android-bundle',width:390,mobile:true}]){
  for(const scenario of ['expired-new-purchase','failed-purchase','partial-repayment']){
   console.log('START',surface.name,scenario);
   await control(scenario==='partial-repayment'?{reset:true,freshDebt:true}:{reset:true,empty:true,...(scenario==='expired-new-purchase'?{seedPendingPurchase:true,hold:true}:{})});
   const context=await browser.newContext({viewport:{width:surface.width,height:900}}),page=await context.newPage(),errors=[];
   page.setDefaultTimeout(60000);page.on('pageerror',error=>errors.push(error.message));
   if(surface.mobile){
    await page.route('**/*',async route=>{
     const request=route.request(),url=new URL(request.url());
     if(url.pathname.startsWith('/api/v1/')){
      const headers={'Content-Type':'application/json','access-control-allow-origin':'http://127.0.0.1:5173','access-control-allow-headers':'authorization,content-type','access-control-allow-methods':'GET,POST,OPTIONS'};
      if(request.method()==='OPTIONS')return route.fulfill({status:200,headers,body:'{}'});
      const res=await fetch('http://127.0.0.1:19081'+url.pathname+url.search,{method:request.method(),headers:{'Content-Type':'application/json'},...(request.postData()?{body:request.postData()}:{})});
      return route.fulfill({status:res.status,headers,body:await res.text()});
     }
     return ['127.0.0.1','localhost'].includes(url.hostname)?route.continue():route.abort();
    });
    await page.goto('http://127.0.0.1:5173');await page.getByRole('button',{name:/Already have an account/}).click();
    await page.getByLabel('Email address').fill('consumer@example.invalid');await page.locator('input[autocomplete="current-password"]').fill('synthetic-only');
    await page.locator('form button[type="submit"]').click();await page.getByRole('heading',{name:'Hello, Amina',exact:true}).waitFor();
    await page.getByRole('navigation',{name:'Main navigation'}).getByRole('button',{name:'Meters',exact:true}).click();
    await page.locator('.meter-choice').filter({hasText:'00012345678'}).first().click();
   }else{
    await context.addCookies([{name:'Authentication',value:'synthetic-fixture-only',url:'http://localhost:3100',httpOnly:true}]);
    await page.route('**/*',route=>['localhost','127.0.0.1'].includes(new URL(route.request().url()).hostname)?route.continue():route.abort());
   }
   const go=async kind=>{
    if(surface.mobile){
     await page.getByRole('navigation',{name:'Main navigation'}).getByRole('button',{name:kind==='purchase'?'Buy Units':'Loans',exact:true}).click();
     if(kind==='apply')await page.locator('[aria-label="Loan section"]').getByRole('button',{name:'Apply for Loan',exact:true}).click();
    }else await page.goto('http://localhost:3100/dashboard/'+({purchase:'buy-units',apply:'request-loan',loans:'loans'}[kind])+'/');
    if(!surface.mobile){
     const meter=page.getByRole('combobox',{name:'Selected meter',exact:true});await meter.waitFor();
     await page.waitForFunction(()=>{const el=document.querySelector('select[aria-label="Selected meter"]');return el&&Object.keys(el).some(key=>key.startsWith('__reactProps'));});
     await meter.selectOption('11');
    }
   };
   const review=()=>page.getByRole('button',{name:'Review terms',exact:true});
   try{
    if(scenario==='expired-new-purchase'){
     await go('purchase');await page.getByRole('complementary',{name:'Current checkout'}).waitFor();assert.equal(await review().isDisabled(),true);
     await go('apply');await review().waitFor();await page.waitForFunction(()=>[...document.querySelectorAll('button')].some(b=>b.textContent==='Review terms'&&!b.disabled));
     await control({expirePending:true});await go('purchase');await page.getByText(/Cancelled — confirmation timeout/).first().waitFor();
     assert.equal(await page.getByRole('complementary',{name:'Current checkout'}).count(),0);await page.waitForFunction(()=>[...document.querySelectorAll('button')].some(b=>b.textContent==='Review terms'&&!b.disabled));assert.equal(await review().isEnabled(),true);
    }else if(scenario==='failed-purchase')await go('purchase');
    if(scenario!=='partial-repayment'){
     await page.getByLabel('Amount (UGX)',{exact:true}).fill('10000');await review().click();await page.getByRole('heading',{name:'Review your purchase',exact:true}).waitFor();
     await page.locator('.form-panel').getByLabel('Payer phone number').fill(scenario==='failed-purchase'?'256771234561':'0771234560');
     await page.getByLabel('I accept these test terms.',{exact:true}).check();
     await control({hold:false,confirmPayments:true,onlyLatest:true,failPayments:scenario==='failed-purchase'});
     await page.waitForFunction(()=>[...document.querySelectorAll('button')].some(button=>button.textContent==='Confirm purchase'&&!button.disabled));
     await page.evaluate(()=>window.scrollTo(0,0));
     await page.screenshot({path:directory+surface.name+'-'+scenario+'-review.png',fullPage:true});
     await page.getByRole('button',{name:'Confirm purchase',exact:true}).click();
     await page.locator('.payment-card').getByText(scenario==='failed-purchase'?/Payment failed/:/^Payment completed$/).first().waitFor();
     const stats=(await control({})).stats;assert.equal(stats.initiations,1);assert.deepEqual(stats.newOperationFlags,[true]);assert.deepEqual(stats.submittedAmounts,[10000]);assert.deepEqual(stats.submittedPhones,[scenario==='failed-purchase'?'256771234561':'0771234560']);assert.equal(await page.getByLabel('Sandbox test scenario').count(),0);assert.equal(await page.getByText('A separate EUR 1.00 sandbox authorization will be requested.',{exact:false}).count(),0);
     assert.equal(stats.completions,scenario==='failed-purchase'?0:1);assert.ok(stats.requests.some(path=>path.startsWith('GET momo/status/')));
     const saved=await (await fetch('http://127.0.0.1:19081/api/v1/sandbox/payments/')).json();
     assert.equal(saved.payments[0].reference,stats.lastInitiatedReference);assert.equal(saved.payments[0].status,scenario==='failed-purchase'?'FAILED':'SETTLED');
     assert.equal(await page.locator('.payment-card').count(),1);
    }else{
     await go('loans');await page.getByRole('button',{name:'Make a repayment',exact:true}).first().click();
     await page.getByLabel('Repayment amount (UGX)',{exact:true}).fill('2250');await page.getByRole('button',{name:'Review repayment',exact:true}).click();
     await page.locator('.form-panel').getByLabel('Payer phone number').fill('256771234560');
     await page.getByLabel('I accept these test repayment terms and request a new repayment.',{exact:true}).check();
     await control({confirmPayments:true});await page.getByRole('button',{name:'Confirm repayment',exact:true}).click();
     await page.waitForFunction(()=>document.body.textContent.includes('3,000'));
     const stats=(await control({})).stats;assert.equal(stats.initiations,1);assert.equal(stats.completions,1);
     const saved=await (await fetch('http://127.0.0.1:19081/api/v1/sandbox/payments/')).json();
     assert.equal(saved.payments[0].reference,stats.lastInitiatedReference);assert.equal(saved.payments[0].status,'SETTLED');
     assert.equal(await page.getByRole('textbox',{name:'15-digit electricity token'}).count(),0);
    }
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));assert.deepEqual(errors,[]);
    await page.evaluate(()=>window.scrollTo(0,0));
    await page.screenshot({path:directory+surface.name+'-'+scenario+'.png',fullPage:true,mask:[page.getByRole('textbox',{name:'15-digit electricity token'})]});
    results.push({surface:surface.name,width:surface.width,scenario,newReferenceVerified:true,passed:true});console.log('PASS',surface.name,scenario);await writeFile(directory+'results.json',JSON.stringify({complete:false,results},null,2));
   }catch(error){await page.screenshot({path:directory+'failure.png',fullPage:true});console.error((await page.locator('body').innerText()).slice(-4500));throw error;}
   finally{await context.close();}
  }
 }
 await writeFile(directory+'results.json',JSON.stringify({complete:true,scope:'Actual production web + APK web bundle; synthetic APIs; no live account writes or physical-phone test',results},null,2));console.log(JSON.stringify(results));
}finally{await browser.close();}
