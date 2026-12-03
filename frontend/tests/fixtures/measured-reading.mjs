// Synthetic readings for UI checks only. Not imported by either client bundle.
export function measuredReading(meter, environment, days=7, {stale=false, missing=false, long=false}={}) {
 const now=new Date().toISOString(), measured=new Date(Date.now()-(stale?3600000:1000)).toISOString();
 const total={measured_kwh:null,interval_count:0,covered_ms:0,window_ms:86400000,coverage:'UNAVAILABLE'};
 return {meter,environment,source:'AC_LAB_PZEM',as_of:now,device_bound:true,stale_after_seconds:90,latest_interval:null,
 latest:{device_id:'synthetic-device',binding_epoch:1,baseline:'TEST',measured_at:measured,received_at:measured,freshness:stale?'STALE':'RECENT',sensor_state:missing?'UNAVAILABLE':'OK',fault_status:null,voltage_v:missing?null:'230',current_a:missing?null:'0.2',power_w:missing?null:'46',cumulative_kwh:missing?null:'22.15',remaining_credit_kwh:missing?null:long?'123456789.123456789':'12.75',output_command:'OFF'},
 relay:{authorized:false,state:'ACTIVE',expires_at:null,mode:'PERSISTENT',offline_allowed:true,restart_policy:'AUTO',contact:'UNKNOWN'},
 period:{...total,days,timezone:'UTC',start_at:measured,end_at:now,unallocated_kwh:null,unallocated_interval_count:0},
 daily:Array.from({length:days},(_,i)=>({date:new Date(Date.now()-i*86400000).toISOString().slice(0,10),...total})),history:[],history_truncated:false};
}
