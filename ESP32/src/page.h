#pragma once
#include <Arduino.h>
const char PAGE[] PROGMEM=R"HIFJORD(<!doctype html><html lang="en"><head><meta name="viewport" content="width=device-width,initial-scale=1"><meta charset="utf-8"><title>Hifjord Remote</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#07232d;color:#fffaf0;font:17px system-ui}main{max-width:440px;margin:auto;padding:40px 20px}section{display:grid;grid-template-columns:1fr 1fr;gap:12px}
button{font:600 18px system-ui;min-height:70px;border:none;border-radius:17px;color:inherit;background:#153f4e;touch-action:manipulation}button:active{opacity:.65}button:disabled{opacity:.6}
#sleep{grid-column:span 2}h1{font-size:26px;letter-spacing:-1px;margin:0 0 8px}span{color:#ff9978}small{color:#75efdb;text-transform:uppercase;letter-spacing:2px}
main>p:first-of-type{margin:0 0 36px}h2{margin:6px 0 28px;font-size:29px}p{color:#b5d4db}button:first-child{color:#092a37;background:#72efd2}button:nth-child(2){color:#ff9978}
</style></head><body><main><h1>Hifjord <span>Remote</span></h1><p>Remote only. No audio or Spotify Connect.</p><small id="driver">Receiver</small><h2 id="details">Connecting…</h2>
<section><button id="on">Power on</button><button id="off">Standby</button><button id="down">Volume −</button><button id="up">Volume +</button><button id="mute">Mute</button><button id="unmute">Unmute</button><button id="sleep">Standby in 30 min</button></section><p role="status" id="feedback"></p></main>
<script>
const el=id=>document.getElementById(id),buttons=[...document.querySelectorAll('button')];
let timer=false,busy=false;
async function send(c){
 if(busy)return;
 if(c==='sleep'&&timer)c='cancel';
 if((c==='sleep'||c==='off')&&!confirm(c==='off'?'Switch to standby?':'Standby in 30 minutes, even if someone changes inputs?'))return;
 busy=true;
 if(c!=='status')buttons.forEach(b=>b.disabled=true);
 try{
 const response=await fetch('/api/'+c,{method:'POST',headers:{Authorization:'Bearer '+location.hash.slice(1)},signal:AbortSignal.timeout(6000)});
 if(!response.ok)throw Error('Use the private setup link');
 const s=await response.json();
 for(const k of ['details','driver','feedback'])el(k).textContent=s[k];
 timer=s.timer;el('sleep').textContent=timer?'Cancel standby timer':'Standby in 30 min';
 }catch(e){el('feedback').textContent=e.message;el('details').textContent='Disconnected'}
 finally{busy=false;buttons.forEach(b=>b.disabled=false)}
}
buttons.forEach(b=>b.onclick=()=>send(b.id));
send('status');setInterval(()=>{if(!document.hidden)send('status')},5000);
</script></body></html>)HIFJORD";
