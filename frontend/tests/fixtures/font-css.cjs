// Optional local QA only. Removes Google network dependency for numeric UI tests.
// Never set NEXT_FONT_GOOGLE_MOCKED_RESPONSES for a deployment build.
const {resolve}=require('node:path');
module.exports=new Proxy({}, {get:(_,url)=>{
 const family=new URL(url).searchParams.get('family').split(':')[0].replaceAll('+',' ');
 return `@font-face { font-family: '${family}'; font-style: normal; font-weight: 100 900; font-display: swap; src: url(${resolve(__dirname,'../../src/app/fonts/GeistVF.woff')}) format('woff'); }`;
}});
