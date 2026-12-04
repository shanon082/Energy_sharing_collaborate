import test from 'node:test';
import assert from 'node:assert/strict';
import {sandboxCapabilities, parseTestPayment, testPhone, testMoney} from '../src/lib/sandbox.ts';

const authorization = {policy:'UGX-MTN-NUMERIC-MAP-v2', provider:'MTN_SANDBOX', currency:'EUR',
  amount_mode:'SAME_NUMERIC_AMOUNT', business_currency:'UGX', no_real_money:true, energy_environment:'SANDBOX'};
const reference = '00000000-0000-4000-8000-000000000001';

test('full UGX mapping is advertised explicitly and provider amount must match exactly', () => {
  const caps = sandboxCapabilities({enabled:true, currency:'UGX', environment:'UGX_DEMO', provider:'MTN_SANDBOX',
    physical_delivery:false, purchases:true, repayments:true, authorization});
  assert.equal(caps.currency,'UGX');
  assert.equal(caps.purchases,true);
  const legacy=sandboxCapabilities({enabled:true,currency:'UGX',environment:'UGX_DEMO',provider:'MTN_SANDBOX',
    physical_delivery:false,purchases:true,repayments:true,authorization:{...authorization,policy:'UGX-MTN-TEST-AUTH-v1',amount:'1.00'}});
  assert.equal(legacy.currency,'UGX');assert.equal(legacy.purchases,false);assert.equal(legacy.repayments,false);
  assert.equal(caps.authorizationPolicy,authorization.policy);
  const row = {reference, instruction_id:reference, purpose:'PURCHASE', status:'PENDING', meter_id:7,
    currency:'UGX', environment:'UGX_DEMO', provider:'MTN_SANDBOX', amount:'1000', authorization_policy:authorization.policy,
    provider_receipt:{reference,currency:'EUR',environment:'MTN_SANDBOX',status:'PENDING',amount:'1000',
      purpose:'SANDBOX_COLLECTION',no_real_money:true,transaction_id:null}};
  assert.equal(parseTestPayment(row).amount,'1000');
  for (const amount of ['1.00','999','1001','NaN'])
    assert.throws(()=>parseTestPayment({...row,provider_receipt:{...row.provider_receipt,amount}}));
  assert.equal(testMoney('1000','UGX'),'UGX 1,000');
});

test('phone input accepts Uganda normalization forms and official sandbox numbers', () => {
  for(const phone of ['0771234560','256771234560','256771234561','256771234562','46733123450','46733123453'])
    assert.equal(testPhone(phone),true);
  for(const phone of ['', '077123456', '256671234560','scenario-success'])
    assert.equal(testPhone(phone),false);
});
