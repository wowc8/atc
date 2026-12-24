// Real xterm + shared hook. Synthetic retained ANSI snapshot, mocked transport only.
import { chromium, expect } from '@playwright/test';
import fs from 'node:fs';
const base=process.env.ATC_SMOKE_URL ?? 'http://127.0.0.1:5198';
const out=process.env.ATC_INTERACTION_EVIDENCE ?? new URL('./test-results/terminal-interaction/', import.meta.url).pathname;
fs.mkdirSync(out,{recursive:true});
const report={scope:'Real xterm/shared hook; synthetic ANSI and mocked WebSocket; no backend/provider/session changes',checks:[],errors:[],inputs:[],resizes:[]};
const browser=await chromium.launch();
const page=await browser.newPage({viewport:{width:1440,height:900}});
page.on('pageerror',e=>report.errors.push(String(e)));
const sockets=new Map(),ends=new Map();
const roles=['Tower','Leader','Ace'];
const snapshot=role=>'\x1b[32m'+role+' RETAINED-BEGIN\x1b[0m\r\n'+Array.from({length:1500},(_,i)=>`${role} history ${i}`).join('\r\n')+'\r\n\x1b[36m'+role+' CURRENT-PROMPT>\x1b[0m';
function output(role,text){const ch='terminal:'+role,start=ends.get(ch);ends.set(ch,start+text.length);sockets.get(ch).send(JSON.stringify({channel:ch,data:{type:'output',epoch:role,start,end:start+text.length,text}}));}
await page.routeWebSocket('**/ws',ws=>ws.onMessage(raw=>{const m=JSON.parse(String(raw));if(m.type==='resize')report.resizes.push(m);else if(m.channel==='subscribe'){const ch=m.data[0],role=ch.split(':')[1];sockets.set(ch,ws);if(m.resume)output(role,'\r\nRECONNECTED\r\n');else{const text=snapshot(role);ends.set(ch,text.length);setTimeout(()=>ws.send(JSON.stringify({channel:ch,data:{type:'snapshot',epoch:role,end:text.length,text}})),180);}}else report.inputs.push(m);}));
const check=(name,ok)=>{report.checks.push({name,ok});if(!ok)throw Error(name);};
const state=role=>page.evaluate(role=>{const t=window.interactionTerminals[role].terminal.current,b=t.buffer.active;return {base:b.baseY,view:b.viewportY,text:Array.from({length:b.length},(_,i)=>b.getLine(i).translateToString()).join('\n'),visible:Array.from({length:t.rows},(_,i)=>b.getLine(b.viewportY+i)?.translateToString()).join('\n')};},role);
try {
 await page.goto(base+'/tests/fixtures/terminal-interaction.html');
 for(const role of roles){
  await page.waitForFunction(role=>window.interactionTerminals?.[role]?.terminal.current?.buffer.active.baseY>1400,role);
  await expect(page.locator('#'+role)).toHaveCSS('height','300px');
  await expect.poll(async()=>(await state(role)).visible).toContain(role+' CURRENT-PROMPT>');
  check(role+' initial async long snapshot shows latest prompt and retains start',(await state(role)).text.includes(role+' RETAINED-BEGIN'));
 }
 await page.keyboard.type('NOCLICK');
 await page.evaluate(()=>Object.values(window.interactionTerminals).forEach(t=>{t.terminal.current.focus();t.terminal.current.input('PROGRAMMATIC',true);}));
 await page.waitForTimeout(100);check('keyboard and programmatic xterm input blocked before pointer activation',report.inputs.length===0);
 for(const role of roles){
  const pane=page.locator('#'+role),before=report.inputs.length;
  await pane.click({position:{x:100,y:90}});await page.keyboard.type(role);
  await expect.poll(()=>report.inputs.slice(before).map(m=>m.data).join('')).toBe(role);
  check(role+' click anywhere routes input only to selected terminal',report.inputs.slice(before).every(m=>m.channel==='terminal:'+role));
  check(role+' active cue',await pane.getAttribute('data-terminal-active')==='true');
  // Deterministic window-blur boundary, not native desktop focus acceptance.
  await page.evaluate(()=>window.dispatchEvent(new Event('blur')));
  const blurred=report.inputs.length;
  await page.evaluate(role=>window.interactionTerminals[role].terminal.current.input('BLURRED',true),role);
  await page.keyboard.type('BLURRED');await page.waitForTimeout(60);
  check(role+' window blur revokes input and cue',report.inputs.length===blurred&&await pane.getAttribute('data-terminal-active')==='false');
  await pane.click({position:{x:100,y:90}});
  await page.locator('#outside').click();const n=report.inputs.length;
  await page.evaluate(role=>window.interactionTerminals[role].terminal.current.input('BLOCKED',true),role);
  await page.keyboard.type('OUTSIDE');await page.waitForTimeout(60);
  check(role+' outside click revokes input and cue',report.inputs.length===n&&await pane.getAttribute('data-terminal-active')==='false');
  for(const active of [false,true]) for(const edge of ['top','bottom']){
   if(active) await pane.click({position:{x:100,y:90}});
   await page.evaluate(({role,edge})=>{window.scrollTo(0,100);window.interactionTerminals[role].terminal.current[edge==='top'?'scrollToTop':'scrollToBottom']();},{role,edge});
   const beforeScroll=await page.evaluate(()=>scrollY);await pane.hover();await page.mouse.wheel(0,edge==='top'?-650:650);await page.waitForTimeout(180);
   check(role+(active?' active':' inactive')+' wheel '+edge+' boundary contained on overflowing page',await page.evaluate(()=>scrollY)===beforeScroll);
  }
  await page.locator('#outside').click();
  await page.evaluate(role=>window.interactionTerminals[role].terminal.current.scrollToLine(100),role);const anchor=(await state(role)).view;
  output(role,'\r\n'+Array.from({length:40},(_,i)=>`STREAM ${i}`).join('\r\n')+'\r\n');await page.waitForTimeout(120);
  check(role+' manual scroll anchor stable during streaming',(await state(role)).view===anchor);
  sockets.get('terminal:'+role).close();await page.waitForTimeout(3250);
  check(role+' replay reconnect preserves anchor and retained history',(await state(role)).view===anchor&&(await state(role)).text.includes('RETAINED-BEGIN'));
  await page.evaluate(role=>window.interactionTerminals[role].terminal.current.scrollToBottom(),role);output(role,'\r\nFOLLOW\r\n');await page.waitForTimeout(100);
  check(role+' follow resumes at bottom',(await state(role)).view===(await state(role)).base);
  check(role+' streaming/reconnect never steals focus',await page.evaluate(()=>!document.activeElement?.classList.contains('xterm-helper-textarea')));
 }
 await page.evaluate(()=>window.scrollTo(0,100));await page.mouse.move(1400,750);const y=await page.evaluate(()=>scrollY);await page.mouse.wheel(0,300);await page.waitForTimeout(180);check('outer page scroll normal outside terminals',await page.evaluate(()=>scrollY)>y);
 await page.evaluate(()=>window.scrollTo(0,0));
 await page.locator('#Tower').click({position:{x:100,y:80}});
 await page.locator('#Leader').click({position:{x:100,y:80}});
 const switched = report.inputs.length;
 await page.evaluate(()=>window.interactionTerminals.Tower.terminal.current.input('BLOCKED-OTHER',true));
 await page.keyboard.type('SELECTED');await page.waitForTimeout(100);
 check('switching terminal content revokes previous owner and inputs only selected',report.inputs.slice(switched).every(m=>m.channel==='terminal:Leader')&&report.inputs.slice(switched).map(m=>m.data).join('')==='SELECTED');
 await page.screenshot({path:out+'/roles-active.png'});
 check('no page errors',report.errors.length===0);
} finally {fs.writeFileSync(out+'/report.json',JSON.stringify(report,null,2));await browser.close();}
console.log(JSON.stringify(report.checks,null,2));
