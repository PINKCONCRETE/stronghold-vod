"use strict";
const $ = id => document.getElementById(id);
const $$ = (css, root=document) => [...root.querySelectorAll(css)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const icons = {
  review:"M3 4h18v16H3z M10 9l5 3-5 3z",film:"M3 4h18v16H3z M7 4v16m10-16v16M3 9h4m-4 6h4m10-6h4m-4 6h4",
  adjust:"M3 6h3m5 0h10M3 12h10m5 0h3M3 18h3m5 0h10 M6 6a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0M13 12a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0M6 18a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0",
  keyboard:"M2 5h20v14H2z M5 9h.1m3.5 0h.1m3.3 0h.1m3.4 0h.1m3.4 0h.1M5 12h.1m3.5 0h.1m3.3 0h.1m3.4 0h.1m3.4 0h.1M8 15.5h8",
  download:"M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5",upload:"M12 15V3m-5 5 5-5 5 5M4 15v5h16v-5",
  layers:"m12 3 10 5-10 5L2 8z M2 12l10 5 10-5M2 16l10 5 10-5",
  search:"M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0M16 16l5 5",
  filter:"M3 5h18l-7 8v5l-4 2v-7z",sort:"M3 6h10M3 12h8M3 18h5M17 5v14m-4-4 4 4 4-4",
  left:"m15 6-6 6 6 6",right:"m9 6 6 6-6 6",x:"m6 6 12 12M6 18 18 6",plus:"M5 12h14M12 5v14",
  arrow:"M4 12h16m-7-7 7 7-7 7",down:"M12 4v16m-7-7 7 7 7-7",up:"M12 20V4m-7 7 7-7 7 7",west:"M20 12H4m7-7-7 7 7 7",
  play:"M6 4v16l14-8z",pause:"M6 4h4v16H6zM14 4h4v16h-4z",stepBack:"M17 5v14L7 12zM4 5v14",stepNext:"M7 5v14l10-7zM20 5v14",
  loop:"M17 2l4 4-4 4M3 11V9a3 3 0 0 1 3-3h15M7 22l-4-4 4-4m14-1v2a3 3 0 0 1-3 3H3",
  focus:"M3 9V4h5m8 0h5v5m0 6v5h-5m-8 0H3v-5M15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0",
  expand:"M3 9V3h6M15 3h6v6m0 6v6h-6m-6 0H3v-6",
  frames:"M3 6h18v12H3zM9 6v12m6-12v12",grid:"M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  edit:"m14 5 5 5M4 20l5-1L21 7l-4-4L5 15z",check:"m4 12 5 5L20 6",clock:"M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l4 2",
  alert:"M12 3 2 20h20zM12 9v4m0 3h.01",info:"M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 16v-5m0-3h.01",
  undo:"M4 10h10a6 6 0 0 1 0 12h-3M10 4l-6 6 6 6",save:"M4 3h13l4 4v14H4zM8 3v6h8V3M8 21v-8h9v8",
  list:"M3 6h.1M7 6h14M3 12h.1M7 12h14M3 18h.1M7 18h14",folder:"M3 6V4h7l2 3h9v13H3z",
  file:"M5 3h10l5 5v13H5zM14 3v6h6M9 13h7m-7 4h7",lock:"M5 10h14v11H5zM8 10V7a4 4 0 1 1 8 0v3M12 14v3",
  checkCircle:"M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M8 12l3 3 5-6",
  reload:"M4 10a8 8 0 1 1 1 7 M4 4v6h6",stop:"M5 5h14v14H5z",book:"M3 4h6q3 0 3 3v14q0-3-3-3H3zM21 4h-6q-3 0-3 3v14q0-3 3-3h6z"
};
function icon(name) {
  return `<svg aria-hidden="true" viewBox="0 0 24 24" class="ic" fill="${['play','pause','stepBack','stepNext'].includes(name)?'currentColor':'none'}" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round"><path d="${icons[name]||icons.info}"/></svg>`;
}
$$("i[data-icon]").forEach(el => el.outerHTML=icon(el.dataset.icon));
const key=document.querySelector('[name=desk-key]').content;
const fmt=n=>Number(n).toLocaleString('en-US');
const pad=(n,len=2)=>String(n).padStart(len,'0');
const clamp=(v,a,b)=>Math.min(b,Math.max(a,v));
function stamp(t,ms=false){
  const n=Math.max(0,Math.round(1000*t)), h=Math.floor(n/3600000), m=Math.floor(n/60000)%60, s=Math.floor(n/1000)%60;
  return (h||ms?pad(h)+":":"")+pad(m)+":"+pad(s)+(ms?"."+pad(n%1000,3):"");
}
const opt=(v,label,selected=false)=>`<option value="${esc(v)}"${selected?" selected":""}>${esc(label)}</option>`;
const pill=(s,style="")=>`<span class="pill ${style}">${esc(s)}</span>`;
const selected=(id,list,value)=>{$(id).innerHTML=list.map(([a,b])=>opt(a,b,String(a)===String(value))).join("")};
const empty=(a,b="",c="")=>`<div class="empty">${icon("frames")}<h2>${esc(a)}</h2><p>${esc(b)}</p>${c}</div>`;
let timer;
function toast(msg,error=false) {
  const n=$("notice");
  if($("dialog").open && error) {
    let err=$("modalError");
    if(!err){err=document.createElement('p');err.id='modalError';$("dialogBody").prepend(err)}
    err.textContent=msg;err.scrollIntoView({block:"nearest"});return;
  }
  n.hidden=false;n.classList.toggle("error",error);
  n.innerHTML=icon(error?"alert":"checkCircle")+`<span>${esc(msg)}</span>`;
  clearTimeout(timer);timer=setTimeout(()=>n.hidden=true,error?6000:3000);
}
const failed=e=>toast(e.message||String(e),true);
function modal(title,body,large=false) {
  $("dialogTitle").textContent=title;$("dialogBody").innerHTML=body;
  $("dialog").classList.toggle("large",large);
  if(!$("dialog").open)$("dialog").showModal();
}
function closeModal(){$("dialog").close()}
$("dialogClose").onclick=closeModal;
$("dialog").addEventListener("click",e=>{
  if(e.target!==$("dialog"))return;
  const b=e.target.getBoundingClientRect();
  if(e.clientX<b.left||e.clientX>b.right||e.clientY<b.top||e.clientY>b.bottom)closeModal();
});
async function api(name,data={}) {
  let response;
  try {response=await fetch('/api/'+name,{method:"POST",headers:{"Content-Type":"application/json","X-Desk-Key":key},body:JSON.stringify(data)})}
  catch {throw new Error("连接中断，请确认本地工作台是否正在运行")}
  const value=await response.json();
  if(!response.ok)throw new Error(value.error||"请求失败");
  return value;
}
function download(file,data,lines=false) {
  const raw=lines?data.map(row=>JSON.stringify(row)+"\n").join(""):JSON.stringify(data,null,2);
  const url=URL.createObjectURL(new Blob([raw],{type:lines?"application/x-ndjson":"application/json"}));
  const link=document.createElement("a");link.href=url;link.download=file;link.click();
  setTimeout(()=>URL.revokeObjectURL(url),10000);
}
function pickJSON(use){
  const f=document.createElement('input');f.type='file';f.accept='.json';
  f.onchange=async()=>{try{
    if(!f.files.length)return;
    if(f.files[0].size>12000000)throw new Error('文件超过 12 MB');
    await use(JSON.parse((await f.files[0].text()).replace(/^\uFEFF/,"")));
  }catch(e){failed(e)}};
  f.click();
}
const state={tab:"review",info:null,batch:null,rows:[],edits:{},list:[],mode:"focus",reversed:false,
             event:null,detail:null,request:0,loading:0,visible:0,saving:false,undo:null};
const labels={pending:"待复核",keep:"已确认",skip:"已排除",later:"稍后再看"};
const statusOf=row=>state.edits[row.id]?.state||'pending';
const resolved=row=>['keep','skip'].includes(statusOf(row));
const batchData=()=>({batch:state.batch.id,digest:state.batch.digest});
const changes=row=>({...row,...state.edits[row.id]?.fields});
const frameURL=(source,game,t,size="full")=>"/frame?"+new URLSearchParams({source,game,t:t.toFixed(4),size});
const titleFor=row=>{
  const label=state.info.actions[row.action];
  if(!row.name)return esc(label);
  return esc(row.name)+` <em>· ${esc(label)}</em>`;
};
const draftKey=()=>state.batch&&state.event?`desk:${state.batch.digest}:${state.event.id}`:"";
function draftGet() {
  try{const saved=JSON.parse(sessionStorage.getItem(draftKey()));return saved?.rev===(state.edits[state.event.id]?.rev||0)?saved:null}catch{return null}
}
function draftSet(value) {
  try{if(value)sessionStorage.setItem(draftKey(), JSON.stringify(value));else sessionStorage.removeItem(draftKey())}catch{toast("无法暂存草稿，请点击确认或稍后再看",true)}
}
function batchSelector() {
  selected("batch",state.info.batches.length?state.info.batches.map(b=>[b.id,b.name]):[["","暂无复核批次"]],state.batch?.id);
}
async function openBatch(id){
  const ticket=++state.loading;
  if(state.saving){batchSelector();return}
  stopMedia();disableDecisions(true);$("exportBtn").disabled=true;
  let result;
  try{result=await api("events",{batch:id})}
  catch(e){
    if(state.loading===ticket){batchSelector();disableDecisions(!state.detail);$("exportBtn").disabled=!state.batch}
    throw e;
  }
  if(state.loading!==ticket)return;
  try{sessionStorage.setItem("desk:batch",result.meta.id)}catch{}
  Object.assign(state,{batch:result.meta,rows:result.rows,edits:result.edits,event:null,undo:null,detail:null,reversed:false});
  const b=state.batch;
  batchSelector();$("exportBtn").disabled=false;
  $("batchDesc").textContent=`${b.games} 局  ·  ${b.rounds} 回合  ·  ${fmt(b.total)} 条记录`;
  const games=[...new Set(state.rows.map(r=>r.game))];
  const rounds=[...new Set(state.rows.map(r=>r.round))].sort((a,b)=>a-b);
  selected("game",[["","全部对局"],...games.map(n=>[n,"第 "+n+" 局"])],"");
  selected("round",[["","全部回合"],...rounds.map(n=>[n,"第 "+n+" 回合"])],"");
  const issues=[["","全部线索"]];
  for(const [k,title] of Object.entries({...state.info.specials,noted:"物品复核",shop:"商店疑点"})){
    const n=state.rows.filter(r=>k==="noted"?r.noted:r.focus===k).length;
    if(n)issues.push([k,title+" · "+n]);
  }
  selected("issue",issues,"");
  selected("verdict",[["","全部状态"],...Object.entries(labels)],"");
  $("names").innerHTML=[...new Set(state.rows.flatMap(r=>[r.name,r.target,r.peer]).filter(Boolean))].sort().map(s=>opt(s,s)).join('');
  $("search").value="";$("filters").hidden=true;
  state.mode=state.rows.some(r=>r.focus)?"focus":"all";
  applyList(undefined,true);
}
function applyList(prefer,first=false) {
  const needle=$("search").value.trim().toLowerCase(), issue=$("issue").value,gs=+$("game").value,rr=+$("round").value,st=$("verdict").value;
  const all=state.rows, count=all.filter(r=>r.focus).length;
  $("focusCount").textContent=count||"";
  $$("[data-list]").forEach(el=>el.classList.toggle("on",el.dataset.list===state.mode));
  $("filter").classList.toggle("on",!$("filters").hidden||!!(issue||gs||rr||st));
  state.list=all.filter(r=>{
    if((state.mode==="focus"&&!r.focus)||(state.mode==="done"&&!resolved(r)))return false;
    if((gs&&r.game!==gs)||(rr&&r.round!==rr)||(st&&statusOf(r)!==st))return false;
    if(issue && (issue==="noted"?!r.noted:r.focus!==issue))return false;
    if(needle){
      const v=changes(r);
      return [r.name,v.name,v.target,v.peer,state.info.actions[v.action],v.origin,v.dest,state.edits[r.id]?.note].join(' ').toLowerCase().includes(needle);
    }
    return true;
  });
  if(state.reversed)state.list.reverse();
  $("listLabel").textContent=`复核队列 · ${fmt(state.list.length)} 条`;
  $("sort").querySelector("span").textContent=state.reversed?"时间倒序":"时间顺序";
  let at=prefer?state.list.findIndex(e=>e.id===prefer):-1;
  if(at<0&&first)at=state.list.findIndex(r=>statusOf(r)==="pending");
  if(at<0)at=0;
  thumbs.disconnect();
  $("events").replaceChildren();state.visible=0;
  appendRows(Math.max(55,at+26));
  if(!state.list.length)$("events").innerHTML=empty("没有匹配的动作","可以切换到全部，或清除筛选。",'<button class="button" id="showAll">查看全部</button>');
  if($("showAll"))$("showAll").onclick=()=>{state.mode="all";clearFilters()};
  choose(at);
  updateStats();
}
function appendRows(take=60) {
  const end=Math.min(state.list.length,state.visible+take);
  const html=[];
  for(let i=state.visible;i<end;i++){
    const r=state.list[i],s=statusOf(r),view=changes(r);
    const mark=s==="keep"?icon('checkCircle'):s==="skip"?icon('x'):s==="later"?icon('clock'):r.focus?'<i class="alert-dot"></i>':"";
    html.push(`<button class="event" data-index="${i}" aria-label="第${r.game}局第${r.round}回合 ${esc(view.name)}${state.info.actions[view.action]} · ${labels[s]}"><span class="thumb"><img loading="lazy" alt="" decoding="async" data-path="${frameURL(state.batch.source,r.game,r.time,'tiny')}"><span class="mono">${stamp(r.time)}</span></span><span class="ev-main"><strong>${titleFor(view)}</strong><small>第 ${r.game} 局 · 第 ${r.round} 回合</small></span><span class="ev-badge" data-state="${s}" title="${labels[s]}">${mark}</span></button>`);
  }
  if(html.length)$("events").insertAdjacentHTML("beforeend",html.join(""));
  const nodes=$("events").children;
  for(let i=state.visible;i<end;i++) thumbs.observe(nodes[i].querySelector('img'));
  state.visible=end;
}
const thumbs=new IntersectionObserver(items=>items.forEach(o=>{
  if(o.isIntersecting&&o.target.isConnected){
    o.target.src=o.target.dataset.path;thumbs.unobserve(o.target);
  }
}),{root:$("events"),rootMargin:"90px"});
function updateStats() {
  const all=state.rows, list=state.list;
  const done=list.filter(resolved).length, kept=all.filter(x=>statusOf(x)==="keep").length;
  $("queueStats").innerHTML=`<div class="line"><span>队列进度</span><span class="mono"><b>${fmt(done)}</b> / ${fmt(list.length)}</span></div><div class="meter"><div style="width:${100*done/Math.max(1,list.length)}%"></div></div>`;
  $("exportCount").textContent=kept;$("exportCount").hidden=!kept;
  $("footStatus").innerHTML=icon("lock")+"仅本机保存<span> · </span>"+fmt(kept)+" 已确认<span> · </span>"+fmt(all.filter(r=>statusOf(r)==="skip").length)+" 已排除";
}
function clearFilters() {
  ["search","game","round","issue","verdict"].forEach(id=>$(id).value="");
  applyList();
}

const film=$("film");
const media={key:"",fps:30,time:0,total:0,start:0,end:1,loop:true,playing:false,manual:false,points:[],ticker:0};
function stopMedia() {
  film.pause();media.playing=false;clearTimeout(media.ticker);
  $("play").innerHTML=icon("play");$("screen").classList.add("paused");
}
function drawPosition(t){
  media.time=t;
  $("clock").innerHTML=stamp(t,true).replace(".",'<b>.')+"</b>";
  const f=clamp((t-media.start)/(media.end-media.start),0,1);
  $("seek").value=Math.round(f*1000);$("progress").style.width=100*f+"%";
  const near=media.points.find(p=>Math.abs(p[1]-t)<.55/media.fps);
  $("frameTag").textContent=near?near[0]:media.playing?"片段回放":"原片";
  $$(".shot[data-t]").forEach(btn=>btn.classList.toggle("active",Math.abs(+btn.dataset.t-t)<.55/media.fps));
}
function previewStill(t) {
  const url=frameURL(state.batch.source,state.event.game,t,media.playing?"play":"full");
  $("still").hidden=false;
  $("still").src=url;
}
function gotoTime(t, stop=true) {
  if(!state.event||!Number.isFinite(t))return;
  if(stop)stopMedia();
  t=clamp(t,media.start,media.end);
  drawPosition(t);
  if(!media.manual&&film.readyState>=1) {
    try{film.currentTime=t}catch{media.manual=true}
  }
  if(media.manual||film.readyState<1)previewStill(t);
}
function refreshTime() {
  if(!media.playing||media.manual)return;
  if(film.currentTime>=media.end-.015){
    if(media.loop)gotoTime(media.start,false);else{stopMedia();gotoTime(media.end);return}
  }
  drawPosition(film.currentTime);
  requestAnimationFrame(refreshTime);
}
function stillPlayback(){
  const base=performance.now(),origin=media.time;
  async function tick() {
    if(!media.playing||!media.manual)return;
    const target=origin+(performance.now()-base)*Number($("speed").value)/1000;
    if(target>=media.end){
      if(!media.loop){gotoTime(media.end);return}
      gotoTime(media.start,false);stillPlayback();return;
    }
    const current=state.request;
    drawPosition(target);previewStill(target);
    await $("still").decode().catch(()=>{});
    if(current===state.request&&media.playing)media.ticker=setTimeout(tick,40);
  }
  tick();
}
async function playback(){
  if(!state.event||!state.detail)return;
  if(media.playing){stopMedia();return}
  if(media.time>=media.end-.042)gotoTime(media.start);
  const current=state.request;
  if(!media.manual&&film.readyState===0&&!film.error){
    $("frameTag").textContent="正在缓冲…";
    await Promise.race([new Promise(done=>film.addEventListener("loadedmetadata",done,{once:true})),
                        new Promise(done=>setTimeout(done,1000))]);
    if(current!==state.request||state.tab!=="review")return;
  }
  if(media.playing)return;
  media.playing=true;
  $("screen").classList.remove("paused");$("play").innerHTML=icon("pause");
  if(!media.manual&&film.readyState>=1) {
    film.playbackRate=+$("speed").value;
    try{await film.play();if(current===state.request&&media.playing){$("still").hidden=true;frameReady();refreshTime()}return}
    catch{if(current!==state.request||!media.playing)return}
  }
  media.manual=true;stillPlayback();
}
function loadFilm(r) {
  const identity=state.batch.source+":"+r.game,current=state.request;
  media.start=Math.max(0,r.time-3);media.end=r.time+3;
  media.time=r.time;media.points=[['触发帧',r.time]];
  $("videoNotice").hidden=true;
  $("screen").classList.add("buffering");
  if(media.key!==identity) {
    media.key=identity;media.manual=false;media.fps=30;media.total=0;
    film.src="/video?"+new URLSearchParams({source:state.batch.source,game:r.game});
    film.load();
    api("probe",{source:state.batch.source,game:r.game}).then(p=>{
      if(media.key===identity){media.fps=p.fps;media.total=p.duration;media.end=Math.min(media.end,p.duration-.5/p.fps);
        if(state.event&&state.detail){markers();drawPosition(media.time)}
      }
    }).catch(()=>{if(current===state.request&&film.readyState<1)unavailable()});
  }
  drawPosition(r.time);previewStill(r.time);
  if(film.readyState>=1&&!media.manual)film.currentTime=r.time;
}
film.onloadedmetadata=()=>{
  if(!state.event)return;
  film.currentTime=media.time;
};
film.onseeked=()=>{
  if(!media.manual&&Math.abs(film.currentTime-media.time)<.08&&film.readyState>=2){
    $("still").hidden=true;frameReady();
  }
};
film.onerror=()=>{media.manual=true;if(state.event)previewStill(media.time)};
film.onended=()=>{if(media.loop){stopMedia();gotoTime(media.start);playback()}else stopMedia()};
function frameReady(){
  $("screen").classList.remove("buffering");$("videoNotice").hidden=true;
}
function unavailable(){
  stopMedia();$("screen").classList.remove("buffering");
  $("videoNotice").textContent="无法读取这一帧，请检查录播是否在线";$("videoNotice").hidden=false;
}
$("still").onload=frameReady;
$("still").onerror=()=>{if(state.event&&!$("still").hidden)unavailable()};
function shot([name,t],size="small"){
  const diff=t-state.event.time;
  return `<button class="shot" data-t="${t}" title="${esc(name)}  ${stamp(t,true)}"><span class="pic"><img alt="${esc(name)}" src="${frameURL(state.batch.source,state.event.game,t,size)}"></span><span class="caption"><span class="ellipsis">${esc(name)}</span><span class="mono">${Math.abs(diff)<.005?'0.00s':(diff>0?'+':'')+diff.toFixed(2)+'s'}</span></span></button>`;
}
function evidence(detail) {
  const r=state.event,t=r.time;
  const filtered=detail.points.filter(p=>p[1]>=0&&Math.abs(t-p[1])<=12&&Math.abs(t-p[1])>.01);
  let left=filtered.filter(p=>p[1]<t),right=filtered.filter(p=>p[1]>t);
  const before=['操作前',Math.max(0,t-.65)],after=['操作后',t+.65];
  if(!left.length)left=[before];
  if(!right.length)right=[after];
  const chooseSide=(list,sign)=>{
    let early=list[sign<0?0:list.length-1], late=list[sign<0?list.length-1:0];
    if(early===late) {
      const close=t+sign*.13;
      if(Math.abs(early[1]-t)>.25)late=[sign<0?"触发前":"触发后",Math.max(0,close)];
      else early=sign<0?before:after;
    }
    return sign<0?[early,late]:[late,early];
  };
  const keyPoint=["触发帧",t];
  const display=[...chooseSide(left,-1),keyPoint,...chooseSide(right,1)];
  const timeline=[...new Map([...detail.points,...display].map(a=>[a[1],a])).values()].sort((a,b)=>a[1]-b[1]);
  media.points=timeline;media.start=Math.max(0,Math.min(t-2.5,display[0][1]-.35));
  media.end=Math.min(media.total||Infinity,Math.max(t+2.5,display.at(-1)[1]+.35));
  $("frames").innerHTML=display.map(p=>shot(p)).join("");
  markers();
  $("shotCount").textContent=timeline.length;
  $("snapshotBtn").hidden=!detail.snapshot;
  drawPosition(media.time);
}
function markers(){
  const t=state.event.time;
  $("markers").innerHTML=media.points.filter(p=>p[1]>=media.start&&p[1]<=media.end)
    .map(p=>`<span class="${p[1]===t?'main':''}" style="left:${100*(p[1]-media.start)/Math.max(.001,media.end-media.start)}%"></span>`).join("");
  $("extend").disabled=media.start===0&&media.total>0&&media.end>=media.total-1/media.fps;
}
$("extend").onclick=()=>{
  if(!state.detail)return;
  media.start=Math.max(0,media.start-5);
  media.end=Math.min(media.total||Infinity,media.end+5);
  markers();drawPosition(media.time);
  toast(`回看范围  ${stamp(media.start)}  –  ${stamp(media.end)}`);
};
function jump(t) {
  if(t<media.start||t>media.end) {
    media.start=Math.max(0,Math.min(media.start,t-.5));media.end=Math.min(media.total||Infinity,Math.max(media.end,t+.5));
    markers();
  }
  gotoTime(t);
}
function showSnapshot() {
  const s=state.detail?.snapshot;if(!s)return;
  const rows=s.cells.map(c=>`<tr><td class="mono">${esc(c.cell)}</td><td>${esc(c.name||"未识别")}</td><td>${esc(c.facing||"—")}</td><td>${c.review?pill("待核","gold"):pill("已检测")}</td></tr>`).join("");
  modal("开场棋盘",`<p>第 ${state.event.game} 局 · 第 ${state.event.round} 回合。开战时点的格位只能作为整备动作的复核线索。</p>
  ${Number.isFinite(s.time)?`<img class="board-shot" alt="开战画面" src="${frameURL(state.batch.source,state.event.game,s.time)}">`:""}
  <table><thead><tr><th>格位</th><th>角色</th><th>朝向</th><th>状态</th></tr></thead><tbody>${rows||'<tr><td colspan="4">这一回合没有可用的格位记录</td></tr>'}</tbody></table>`,true);
}
function neighborPanel(r){
  const group=state.rows.filter(x=>x.round===r.round&&x.game===r.game);
  const i=group.indexOf(r),start=clamp(i-1,0,Math.max(0,group.length-3));
  $("neighbors").innerHTML=`<span>相邻动作</span><div class="neighbor-chain">${group.slice(start,start+3).map(e=>`<button class="${e===r?'active':''}" data-near="${e.id}" title="转到全部动作中的这一条">${titleFor(changes(e))}</button>`).join(icon("right"))}</div>`;
}
async function choose(i) {
  const current=++state.request;
  stopMedia();state.event=state.list[i]||null;state.detail=null;
  $("prev").disabled=i<=0;$("next").disabled=i<0||i>=state.list.length-1;
  const r=state.event;
  $("monitor").hidden=!r;$("decision").hidden=!r;$("empty").hidden=!!r;
  $("position").innerHTML=r?`<strong>${pad(i+1)}</strong> / ${pad(state.list.length)}`:"— / —";
  $("inbox").classList.remove("shown");
  if(!r){
    disableDecisions(true);
    $("context").innerHTML="<strong>动作复核</strong>";$("editor").replaceChildren();$("status").replaceChildren();
    $("empty").innerHTML=empty("暂无待显示的动作",state.rows.length?"调整左侧筛选条件后重试":"选择其他批次或新建一次扫描");
    if(state.undo){
      $("empty").insertAdjacentHTML("beforeend",'<button class="button" id="undoLast">撤销上一条操作</button>');
      $("undoLast").onclick=undo;
    }
    return;
  }
  if(i>=state.visible)appendRows(i-state.visible+25);
  const list=$("events"),row=list.children[i];
  list.querySelector(".active")?.classList.remove("active");row?.classList.add("active");
  if(row){
    const box=row.getBoundingClientRect(),bounds=list.getBoundingClientRect();
    if(box.bottom>bounds.bottom||box.top<bounds.top)list.scrollTop+=box.top-bounds.top-(bounds.height-box.height)/2;
  }
  $("context").innerHTML=`<strong>第 ${r.game} 局</strong>${icon('right')}<strong>第 ${r.round} 回合</strong><span class="rule"></span><small class="ellipsis">${titleFor(changes(r))}</small>`;
  $("frames").innerHTML="";$("editor").innerHTML='<span class="spinner"></span>';
  $("status").replaceChildren();$("snapshotBtn").hidden=true;$("markers").replaceChildren();
  $("stage").scrollTop=0;
  if(matchMedia("(max-width:730px)").matches)$("review").scrollTop=0;
  disableDecisions(true);
  loadFilm(r);neighborPanel(r);
  try{
    const d=await api("detail",{...batchData(),id:r.id});
    if(current!==state.request)return;
    state.detail=d;evidence(d);editor();disableDecisions(state.saving);
  }catch(e){if(current===state.request){failed(e);$("batch").disabled=false}}
}
function stepEvent(d){
  const i=state.list.indexOf(state.event)+d;
  if(i>=0&&i<state.list.length&&!state.saving)choose(i);
}
function stepFrame(d){gotoTime((Math.round(media.time*media.fps)+d)/media.fps)}
$("screen").onclick=$("play").onclick=playback;
$("frameBack").onclick=()=>stepFrame(-1);$("frameNext").onclick=()=>stepFrame(1);
$("prev").onclick=()=>stepEvent(-1);$("next").onclick=()=>stepEvent(1);
$("seek").oninput=e=>gotoTime(media.start+e.target.value/1000*(media.end-media.start));
$("speed").onchange=()=>{film.playbackRate=+$("speed").value;if(media.playing&&media.manual){stopMedia();playback()}};
$("locate").onclick=()=>gotoTime(state.event.time);
$("loop").onclick=()=>{$("loop").setAttribute("aria-pressed",String(media.loop=!media.loop))};
$("expand").onclick=async()=>{
  const p=$("player");
  if(document.fullscreenElement)return document.exitFullscreen();
  if(p.classList.contains("enlarged"))return p.classList.remove("enlarged");
  try{await p.requestFullscreen()}catch{p.classList.toggle("enlarged")}
};
$("snapshotBtn").onclick=showSnapshot;
$("moreShots").onclick=()=>{if(!state.detail)return;stopMedia();modal("全部证据帧",`<p>点击画面定位原片。时间为相对触发帧的偏移。</p><div class="shot-grid">${media.points.map(p=>shot(p)).join("")}</div>`,true);drawPosition(media.time)};
document.addEventListener('click',e=>{
  const shotEl=e.target.closest('[data-t]');if(shotEl){if($("dialog").open)closeModal();jump(+shotEl.dataset.t)}
  const nb=e.target.closest("[data-near]");if(nb){state.mode="all";["game","round","issue","search","verdict"].forEach(id=>$(id).value="");applyList(nb.dataset.near)}
});

const reasonText={
  missing_view:"起点或落点被遮挡，请核对相邻帧，判断是调位、交换还是拿起放回。",
  unchanged:"拖动前后位置相同，留意是否转向或放回。",
  other_changes:"同一时间有多个位置变化，请核对交换对象。",
  aim_conflict:"朝向与落点不一致，请核对方向提示。",
  incomplete_transition:"拖动前后缺少连续证据，请核对起点和落点。",
  unlocated:"无法确定入手位置，请核对队列变化。",
  held:"只观察到拿起和松手，未确认位置变化。"
};
const kindText={player_candidate:"玩家动作候选",observation:"画面观察",automatic:"自动结算"};
const input=(label,name,value,placeholder="",extra="")=>`<label class="field"><span>${label}</span><input type="text" name="${name}" placeholder="${esc(placeholder)}" value="${esc(value)}" maxlength="48" autocomplete="off" ${extra}></label>`;
const pick=(label,name,values,selection)=>`<label class="field"><span>${label}</span><select name="${name}">${values.map(([v,s])=>opt(v,s,String(v)===String(selection??""))).join('')}</select></label>`;
let editing={};
function extraFields(v){
  const a=v.action,d=state.detail;
  const nameLabel=['equip','use','item_drag','item_move'].includes(a)?'物品名称':a==='buy'?'商品名称':["reward","choice","band","observe"].includes(a)?'名称':'干员名称';
  let content="";
  if(!['upgrade','refresh','ready','cancel','freeze','unfreeze'].includes(a))content+=input(nameLabel,'name',v.name,'未识别，手动输入','list="names"');
  if(state.info.moves.includes(a)||['sell','equip','use','promote'].includes(a)){
    content+=`<div class="split-fields">${input("起点","origin",v.origin,"如 h6") }${icon('arrow')}${input("终点","dest",v.dest,"如 7,9")}</div>`;
    if(["swap","reorder","item_move"].includes(a))content+=input("交换对象","peer",v.peer,"另一名干员或物品",'list="names"');
    if(["equip","use","item_drag"].includes(a))content+=input("使用目标","target",v.target,"干员或物品目标",'list="names"');
    if(!['sell','equip','use','item_drag','item_move'].includes(a)){
      content+=`<div class="field"><span>画面朝向</span><div class="faces" role="group" aria-label="朝向">${[['','未定'],['左','west'],['上','up'],['下','down'],['右','arrow']].map(([face,i])=>`<button data-face="${face}" class="${face===(v.facing||'')?'on':''}" aria-pressed="${face===(v.facing||'')}" title="${face||'未定'}">${face?icon(i):i}</button>`).join("")}</div></div>`;
    }
  }
  if(a==='refresh')content+=pick("刷新费用","payment",[["","请核对扣费"],["free","免费次数"],["paid","金币支付"]],v.payment);
  if(a==='buy')content+=pick("购买槽位","slot",[["","请选择槽位"],...Array.from({length:d.slots},(_,i)=>[i,`第 ${i+1} 格`])],v.slot);
  if(a==='reward'||a==='choice')content+=pick("所选位置","option",[["","未定"],...Array.from({length:6},(_,i)=>[i,`第 ${i+1} 项`])],v.option);
  if(a==='upgrade')content+=pick("升本后等级","level",[["","未定"],...[2,3,4,5,6].map(n=>[n,`等级 ${n}`])],v.level);
  return content;
}
function saveDraft() {
  if(!state.event||!state.detail||!$('note'))return;
  draftSet({fields:editing,note:$("note").value,rev:state.edits[state.event.id]?.rev||0});
  $("saveMsg").innerHTML=icon("edit")+"草稿暂存于此标签页";
}
function editor(reset=false){
  const r=state.event,d=state.detail,old=state.edits[r.id],status=statusOf(r);
  const draft=reset?null:draftGet();
  const active=reset?null:draft||old;
  editing={...r,...active?.fields};
  $("status").innerHTML=pill(labels[status],({keep:"green",later:"blue",pending:"gold"})[status]||"");
  let reason=reasonText[d.basis]||'请比对动作前后的画面，核对干员与位置。';
  if(r.focus==='rollCost')reason="商店卡面已更新，但扣费证据不完整。请核对金币和免费次数。";
  if(r.focus==='unknownGear')reason="检查松手后的装备条和物品栏，区分穿戴、使用和放回。";
  if(r.focus==='shop')reason="商店前后状态有疑点，请核对商品、槽位或刷新费用。";
  let hint=r.focus?`<div class="explain">${icon('alert')}<div><strong>${esc(state.info.specials[r.focus]||"商店待核")}</strong>${reason}</div></div>`:"";
  if(d.prior)hint+=`<div class="explain prior">${icon("book")}<div><strong>物品复核记录</strong>${esc(d.prior.filter(Boolean).join(" · ")||"已查看，未填写说明")}</div></div>`;
  const acts=Object.entries(state.info.actions).filter(([k])=>!state.batch.shop||state.info.shopActions.includes(k));
  if(state.batch.shop&&r.action==="observe")acts.unshift(["observe","待判定"]);
  const info=[["检测类型",kindText[r.kind]],["初筛动作",state.info.actions[d.rawAction]||d.rawAction],["复查建议",state.info.actions[r.action]],["推断意图",d.intent],
              ["局内编号",d.ref],["识别依据",d.basis],["待补参数",d.missing.join(" · ")],["扫描标记",d.flags.join(" · ")]];
  $("editor").innerHTML=hint+`<div class="edit-top"><span>${esc(kindText[r.kind]||'动作候选')}</span><button id="resetForm" class="link">${icon("reload")}恢复识别值</button></div>
    ${pick("动作类型","action",acts,editing.action)}
    <div id="extraFields">${extraFields(editing)}</div>
    <label class="field"><span>复核备注 <small>（仅本地）</small></span><textarea id="note" rows="2" maxlength="1000" placeholder="补充判断依据或待核问题…">${esc(active?.note)}</textarea></label>
    ${d.facts?.length?`<details class="details clues" open><summary>画面证据</summary><dl>${d.facts.map(([k,v])=>`<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join("")}</dl></details>`:""}
    <details class="details"><summary>识别依据与原始字段</summary><dl>${info.filter(([k,v])=>v).map(([k,v])=>`<dt>${k}</dt><dd>${esc(v)}</dd>`).join("")}</dl></details>
    ${status!=="pending"?'<button class="link" id="reopen">撤回复核，重回待核</button>':""}`;
  $("editor").scrollTop=0;
  $("resetForm").onclick=()=>{editor(true);saveDraft()};
  if($("reopen"))$("reopen").onclick=()=>decide("pending",false);
  $("saveMsg").innerHTML=state.undo?`<button class="link" id="undo">${icon('undo')}撤销上一条操作</button>`:icon('lock')+(draft?"有暂存草稿":"复核结果仅保存于本机");
  if($("undo"))$("undo").onclick=undo;
}
$("editor").oninput=e=>{
  const k=e.target.name;
  if(k){
    const v=e.target.value;
    editing[k]=["level","slot","option"].includes(k)?(v===""?null:+v):v;
    if(k==="action")$("extraFields").innerHTML=extraFields(editing);
  }
  saveDraft();
};
$("editor").onclick=e=>{
  const b=e.target.closest("[data-face]");if(!b)return;
  editing.facing=b.dataset.face;
  $$('[data-face]').forEach(t=>{t.classList.toggle("on",b===t);t.setAttribute("aria-pressed",String(b===t))});
  saveDraft();
};
function disableDecisions(on) {
  $("batch").disabled=state.saving;
  for(const k of ["keep","skip","later"])$(k).disabled=on;
}
function sendable(){
  return Object.fromEntries(Object.entries(editing).filter(([k])=>["action","name","origin","dest","peer","target","facing","slot","option","level","payment"].includes(k)));
}
async function decide(status,advance=true) {
  if(!state.event||!state.detail||state.saving)return;
  const r=state.event,old=state.edits[r.id];
  const value={state:status,rev:old?.rev||0,note:$("note").value,fields:sendable()};
  const i=state.list.indexOf(r),thisBatch=state.batch.id;
  const next=advance?state.list.slice(i+1).concat(state.list.slice(0,i)).find(x=>statusOf(x)==="pending"):null;
  state.saving=true;disableDecisions(true);stopMedia();
  try{
    const result=await api("review",{...batchData(),id:r.id,value});
    if(thisBatch!==state.batch.id)return;
    state.edits[r.id]=result;
    state.undo={id:r.id,old:old||{state:"pending"},rev:result.rev};
    if(state.event===r)draftSet(null);
    const goto=next?.id||(!advance?r.id:state.list[i+1]?.id||r.id);
    applyList(goto);
    toast(advance&&!next&&state.mode!=="done"?"当前队列没有未处理的动作":labels[status]+" · 已保存");
  }catch(e){failed(e)}
  finally{state.saving=false;disableDecisions(!state.detail)}
}
async function undo(){
  const prev=state.undo;
  if(!prev||state.saving)return;
  state.saving=true;disableDecisions(true);
  try{
    const result=await api("review",{...batchData(),id:prev.id,value:{...prev.old,rev:prev.rev}});
    state.edits[prev.id]=result;state.undo=null;
    if(state.mode==="done")state.mode="all";
    $("verdict").value="";applyList(prev.id);toast("已撤销上一条复核");
  }catch(e){failed(e)}finally{state.saving=false;disableDecisions(!state.detail)}
}
$("keep").onclick=()=>decide("keep");
$("skip").onclick=()=>decide("skip");
$("later").onclick=()=>decide("later");
$("events").onclick=e=>{const t=e.target.closest("[data-index]");if(t&&!state.saving)choose(+t.dataset.index)};
$("events").onscroll=()=>{const list=$("events");if(list.scrollHeight-list.scrollTop-list.clientHeight<280)appendRows()};
$("batch").onchange=e=>openBatch(e.target.value).catch(failed);
$("filter").onclick=()=>{$("filters").hidden=!$("filters").hidden;$("filter").classList.toggle("on",!$("filters").hidden||["game","round","issue","verdict"].some(k=>$(k).value))};
$("sort").onclick=()=>{state.reversed=!state.reversed;applyList()};
$("listTabs").onclick=e=>{const b=e.target.closest("[data-list]");if(b){state.mode=b.dataset.list;$("verdict").value="";$("issue").value="";applyList(null,true)}};
let delay;
$("search").oninput=()=>{clearTimeout(delay);delay=setTimeout(()=>applyList(),120)};
["game","round","issue","verdict"].forEach(id=>$(id).onchange=()=>{
  if($("issue").value==="noted"||$("verdict").value)state.mode="all";
  applyList();
});
$("clearFilters").onclick=clearFilters;
$("showInbox").onclick=()=>$("inbox").classList.add("shown");
$("scrim").onclick=$("closeInbox").onclick=()=>$("inbox").classList.remove("shown");
$("exportBtn").onclick=()=>{
  if(!state.batch)return toast("请先选择复核批次",true);
  stopMedia();
  const kept=state.rows.filter(x=>statusOf(x)==="keep").length;
  modal("导出复核结果",`<p><strong>${esc(state.batch.name)}</strong><br>按整个批次导出，当前筛选不会改变导出范围。</p>
  <button class="export-option" id="downloadLabels" ${kept?'':'disabled'}>${icon("file")}<div><strong>已确认标签 · JSONL</strong><small>${fmt(kept)} 条，去除备注、路径和原片时间</small></div>${icon('download')}</button>
  <button class="export-option" id="downloadReview">${icon("save")}<div><strong>本地复核存档 · JSON</strong><small>包括确认、排除、稍后再看和人工备注，请勿公开</small></div>${icon('download')}</button>
  <button id="restore" class="link accent">${icon('upload')}导入同批次复核存档</button>`);
  async function save(kind){
    try{const res=await api("export",{...batchData(),kind});download(state.batch.id+(kind==="labels"?".checked.jsonl":".review.local.json"),res,kind==="labels");closeModal();toast("已生成下载文件")}catch(e){failed(e)}
  }
  $("downloadLabels").onclick=()=>save("labels");$("downloadReview").onclick=()=>save("backup");
  $("restore").onclick=()=>pickJSON(async backup=>{
    const result=await api("restore",{...batchData(),backup});
    closeModal();await openBatch(state.batch.id);
    toast(`新增 ${Object.keys(result).length} 条复核，已跳过本机已有记录`);
  });
};

const runForm={source:"",games:new Set(),rounds:new Set(),mode:"shop",name:""};
const modeNames={shop:"商店动作",board:"商店与开场棋盘",full:"完整整备轨迹"};
const currentSource=()=>state.info.sources.find(s=>s.id===runForm.source);
const runActive=()=>state.info.jobs.find(r=>r.state==="running"||r.state==="stopping");
function pickSource(id) {
  const src=state.info.sources.find(s=>s.id===id)||state.info.sources[0];
  runForm.source=src?.id||"";
  const game=src?.games.find(g=>g.ready);
  runForm.games=new Set(game?[game.game]:[]);
  runForm.rounds=new Set(game?[game.rounds[0].n]:[]);
}
function runSelection(){
  return (currentSource()?.games||[]).flatMap(g=>g.ready&&runForm.games.has(g.game)?g.rounds.filter(r=>runForm.rounds.has(r.n)).map(r=>[g.game,r.n]):[]);
}
function renderScan() {
  const s=currentSource(),p=state.info.settings.value;
  const options=state.info.sources.map(x=>opt(x.id,`${x.name} · ${x.games.length} 局`,x.id===s?.id)).join("");
  const games=s?.games||[],rounds=[...new Set(games.flatMap(g=>g.rounds.map(r=>r.n)))].sort((a,b)=>a-b);
  const modes=[["shop","仅识别购买、扣费、升本和冻结"],["board","追加站位、角色与朝向快照"],["full","连续追踪干员、物品和操作，耗时较长"]];
  $("scan").innerHTML=`<div class="page-inner">
    <div class="page-top"><div><h1>录播与扫描</h1><p>选择要处理的整备片段。每次扫描独立保存，原有批次可继续复核。</p></div>
      <button class="button" id="makeSource">${icon("plus")}新建片段清单</button></div>
    <div class="two-col">
      <div class="card scan-card">
        <div class="line"><h2>录播清单</h2><select class="compact" id="pickSource" aria-label="切换录播清单">${options}</select></div>
        <div class="section-title"><span>选择对局 <small id="gameTotal"></small></span><button class="link" id="gamesAll">全选 / 清空</button></div>
        <div id="gameGrid">${games.map(g=>`<button class="game-tile" data-game="${g.game}" ${g.ready?'':'disabled'} title="${esc(g.file)}">
        <div class="game-img">${g.ready?`<img src="${frameURL(s.id,g.game,g.rounds[0].start+.2,'small')}" loading="lazy" alt="">`:"原片缺失"}<span>${icon('check')}</span></div>
        <div class="line"><strong>第 ${g.game} 局</strong><small>${g.rounds.length} 回合</small></div></button>`).join("")||empty("还没有录播清单","点击右上角新建清单或在启动时指定 --jobs。")}</div>
        <div class="section-title"><span>选择回合</span><button class="link" id="roundsAll">全选 / 清空</button></div>
        <div id="rounds">${rounds.map(n=>`<button data-round="${n}">${n}</button>`).join("")}</div>
        <small class="block" id="roundTip"></small>
      </div>
      <div class="card plan"><h2>扫描任务</h2>
        ${input("批次名称","runName",runForm.name,"留空按清单和时间命名")}
        <div class="section-title">扫描范围</div>
        <div id="scanModes">${modes.map(([k,desc])=>`<button data-mode="${k}" ${state.info.features[k]?'':'disabled'}><span></span><div>${modeNames[k]}<small>${state.info.features[k]?desc:'资源不足，请检查本机资源'}</small></div></button>`).join("")}</div>
        <div class="current-config"><div class="line"><strong>${esc(p.name)}</strong><button id="goSetup" class="link">调整配置 ${icon("right")}</button></div>
        <small>${p.hz} 帧/秒 · ${p.templatesOnly?'纯模板':'模板 + 本地 OCR'} · ${state.info.resources.filter(r=>r.ready).length} 项资源</small></div>
        <div class="line" id="planStats"></div>
        <button class="button primary" id="start">${icon("play")}开始扫描</button>
      </div>
    </div>
    <div class="jobs-title line"><h2>任务记录</h2><button class="link" id="jobRefresh">${icon("reload")}刷新</button></div>
    <div id="jobs"></div>
  </div>`;
  $("makeSource").onclick=()=>newSource().catch(failed);
  $("pickSource").onchange=e=>{pickSource(e.target.value);renderScan()};
  $("gamesAll").onclick=()=>{
    const list=games.filter(g=>g.ready).map(g=>g.game);
    runForm.games=new Set(runForm.games.size===list.length?[]:list);drawPlan();
  };
  $("roundsAll").onclick=()=>{
    const list=rounds.filter(n=>games.some(g=>runForm.games.has(g.game)&&g.rounds.some(r=>r.n===n)));
    runForm.rounds=new Set(list.every(n=>runForm.rounds.has(n))?[]:list);drawPlan();
  };
  $("scan").querySelector('[name=runName]').oninput=e=>runForm.name=e.target.value;
  $("goSetup").onclick=()=>go("setup");
  $("scanModes").onclick=e=>{const m=e.target.closest("[data-mode]");if(m){runForm.mode=m.dataset.mode;drawPlan()}};
  for(const [id,key,field] of [['gameGrid','game','games'],['rounds','round','rounds']]){
    $(id).onclick=e=>{const b=e.target.closest('button');if(!b||b.disabled)return;
      const set=runForm[field],n=+b.dataset[key];set.has(n)?set.delete(n):set.add(n);drawPlan()};
  }
  $("start").onclick=async()=>{
    $("start").disabled=true;
    try{
      const id=state.info.settings.rev;
      const job=await api("scan",{source:s.id,name:runForm.name,mode:runForm.mode,rev:id,windows:runSelection()});
      state.info.jobs.unshift(job);renderRuns();
      toast("已启动独立扫描任务");$("jobs").scrollIntoView({behavior:"smooth",block:"nearest"});
    }catch(e){failed(e)}
    drawPlan();
  };
  $("jobRefresh").onclick=poll;
  $("jobs").onclick=async e=>{
    const button=e.target.closest("button");if(!button)return;
    try{
      if(button.dataset.cancel){button.disabled=true;await api("cancel",{id:button.dataset.cancel});await poll()}
      if(button.dataset.open){await reloadState();await openBatch(button.dataset.open);go("review")}
    }catch(ex){failed(ex)}
  };
  drawPlan();renderRuns();
}
function drawPlan(){
  const games=currentSource()?.games||[],win=runSelection();
  $("gameTotal").textContent=`(已选 ${runForm.games.size} 局)`;
  for(const el of $$("[data-game]",$("gameGrid")))el.setAttribute("aria-pressed",runForm.games.has(+el.dataset.game));
  for(const el of $$("[data-round]",$("rounds"))){
    el.disabled=!games.some(g=>runForm.games.has(g.game)&&g.rounds.some(w=>w.n===+el.dataset.round));
    el.setAttribute("aria-pressed",!el.disabled&&runForm.rounds.has(+el.dataset.round));
  }
  for(const el of $$("[data-mode]",$("scanModes")))el.setAttribute("aria-pressed",el.dataset.mode===runForm.mode);
  let span=0;
  for(const g of games)if(runForm.games.has(g.game))for(const w of g.rounds)if(runForm.rounds.has(w.n))span+=w.end-w.start;
  $("planStats").innerHTML=`<span>共 <b>${win.length}</b> 个片段</span><span class="mono">${stamp(span)}</span>`;
  $("roundTip").textContent=runForm.mode==="full"?"整备队列依赖前序动作。建议从第 1 回合开始连续选择。":"只扫描选中对局里实际存在的回合。";
  $("start").disabled=!win.length||!!runActive()||!state.info.features[runForm.mode];
  $("start").innerHTML=runActive()?"正在扫描…":icon("play")+"开始扫描";
}
function renderRuns(){
  $("runLight").hidden=!runActive();
  if(!$("jobs"))return;
  const open=new Set($$("details[open]",$("jobs")).map(e=>e.id));
  $("jobs").innerHTML=state.info.jobs.map(j=>{
    if(j.state==="offline")return `<article class="card run"><div class="line"><h3>${esc(j.name)}</h3>${pill(j.stage,"gold")}</div><small>${esc(j.error)}</small></article>`;
    const running=["running","stopping"].includes(j.state),done=j.state==="done";
    const logs=`${(j.logs||[]).join("\n")}${j.error?"\n"+j.error:""}`;
    return `<article class="card run"><div class="line"><div><div class="inline"><h3>${esc(j.name)}</h3>${pill(j.stage,done?"green":running?"gold":j.state==="failed"?"red":"")}</div>
    <small>${new Date(j.created*1000).toLocaleString('zh-CN',{hour12:false})} · ${modeNames[j.mode]} · ${j.games} 局 / ${j.count} 回合 · ${j.hz} 帧/秒</small></div>
    <div class="actions">${running?`<span class="mono">${j.progress}%</span><button class="button" data-cancel="${j.id}" ${j.state==="stopping"?"disabled":""}>${icon('stop')}停止</button>`:done?`<button class="button" data-open="${j.id}">打开复核 ${icon('right')}</button>`:""}</div></div>
    ${running?`<div class="meter"><div style="width:${j.progress}%"></div></div>`:""}
    ${logs?`<details id="log-${j.id}" ${open.has("log-"+j.id)||j.state==="failed"?"open":""}><summary>运行日志 · 阶段 ${j.step} / ${j.total}</summary><pre>${esc(logs)}</pre></details>`:""}
    </article>`;
  }).join("")||'<div class="card empty-text">尚无扫描任务。完成扫描后，可从这里打开结果。</div>';
  drawPlan();
}
async function reloadState(){
  state.info=await api('bootstrap');
  batchSelector();
}
let polling=false;
async function poll(){
  if(polling)return;
  polling=true;
  try{
    const last=runActive();
    const jobs=await api('runs');
    $("online").classList.remove("off");$("online").lastChild.textContent="本地运行";
    const changed=JSON.stringify(jobs)!==JSON.stringify(state.info.jobs);
    state.info.jobs=jobs;
    if(changed){
      if(jobs.some(j=>j.state==="done"&&!state.info.batches.some(b=>b.id===j.id)))await reloadState();
      renderRuns();
      if(last&&!runActive())toast("扫描任务"+(jobs.find(j=>j.id===last.id)?.stage||"已结束"));
    }
  }catch(e){$("online").classList.add("off");$("online").lastChild.textContent="连接中断"}
  finally{polling=false}
}
async function newSource(){
  const paths=await api("media");
  const pathInfo=`<p class="path">将新录播放入 <code>${esc(state.info.inbox)}</code>，重新打开此窗口即可选择。也可在启动时指定 --media-root。</p>`;
  if(!paths.length)return modal("添加本地录播",pathInfo);
  modal("新建片段清单",`${input("清单名称","sourceName","","例如 复奏复盘")}
    ${pick("本地录播","clip",paths.map(p=>[p.id,p.name]),paths[0].id)}
    <label class="field"><span>整备时间段 · 每行填写局号、回合、开始、结束</span>
    <textarea rows="5" id="windows" placeholder="1, 1, 00:10:32.68, 00:10:51.66&#10;1, 2, 679.017, 702.333"></textarea>
    <small>时间可用秒或 时:分:秒，逗号和空格均可分隔。</small></label>
    ${pathInfo}<div class="line"><label class="inline"><input type="checkbox" id="bonus" checked>复奏策略</label><button class="button primary" id="importSource">创建清单</button></div>`);
  $("importSource").onclick=async()=>{
    function seconds(str){const parts=str.split(":");if(parts.length>3||!parts.every(v=>/^\d+(\.\d+)?$/.test(v)))throw new Error("请检查时间格式");return parts.reduce((a,b)=>a*60+Number(b),0)}
    try{
      const media=$("dialogBody").querySelector('[name=clip]').value;
      const windows=$("windows").value.trim().split(/\r?\n/).filter(s=>s.trim()).map((s,i)=>{
        const a=s.trim().split(/[\s,，]+/);if(a.length!==4)throw new Error("第 "+(i+1)+" 行需要填写四列");
        return {game:+a[0],round:+a[1],start:seconds(a[2]),end:seconds(a[3]),media};
      });
      const src=await api("add-source",{name:$("dialogBody").querySelector('[name=sourceName]').value,windows,reprise:$("bonus").checked});
      state.info.sources.push(src);closeModal();pickSource(src.id);renderScan();toast("已保存本地片段清单");
    }catch(e){failed(e)}
  };
}

const cfg={tab:"rules",value:null,dirty:false,cues:null,roi:"shop",index:0,game:null,source:null,round:null,group:"",query:"",shot:null};
const areaLabels={shop:"商店卡槽",anchor:"等级面板",gold:"金币数字",free:"免费次数"};
const areaColors={shop:"#ffca54",anchor:"#68d4c2",gold:"#86aaff",free:"#dc9ef9"};
function flag(key,title,text,enabled=true) {
  return `<label class="flag"><span>${title}<small>${text}</small></span><input type="checkbox" data-flag="${key}" ${cfg.value[key]?"checked":""} ${enabled?"":"disabled"}></label>`;
}
function dirty(on=true){
  cfg.dirty=on;
  if($("configStatus"))$("configStatus").innerHTML=on?pill("未保存","gold"):pill("已保存","green");
}
function renderSetup(){
  if(!cfg.value)cfg.value=structuredClone(state.info.settings.value);
  $("setup").innerHTML=`<div class="page-inner">
    <div class="page-top"><div><div class="inline"><h1>识别配置</h1><span id="configStatus"></span></div><p>保存后用于后续扫描。正在运行的任务与旧批次保持原有配置。</p></div>
    <div class="actions wrap"><button id="resetSettings" class="link">恢复默认</button>
    <button class="button" id="importSettings">${icon('upload')}导入</button>
    <button class="button" id="exportSettings">${icon('download')}导出方案</button>
    <button class="button primary" id="saveSettings">${icon("save")}保存配置</button></div></div>
    <div class="sections">${[["rules","扫描规则"],["roi","区域校准"],["templates","控件模板"],["resources","本机资源"]].map(([key,name])=>`<button data-section="${key}" class="${cfg.tab===key?"on":""}">${name}</button>`).join('')}</div>
    <div id="panel"></div>
  </div>`;
  dirty(cfg.dirty);
  $$("[data-section]").forEach(b=>b.onclick=()=>{cfg.tab=b.dataset.section;renderSetup()});
  $("resetSettings").onclick=()=>{
    cfg.value=structuredClone(state.info.defaults);dirty();renderSetup();toast("已恢复默认草稿，保存后生效");
  };
  $("importSettings").onclick=()=>pickJSON(async x=>{
    const defaults=state.info.defaults;
    const pure=Object.keys(areaLabels).every(k=>Array.isArray(x[k])&&x[k].length===4);
    if(pure)x={...cfg.value,roi:x};
    if(x.schema==="vodpipe.controls.1"){
      if(x.cards?.length||Object.keys(x.reviews||{}).length)throw new Error("工作台仅导入控件参数，请使用不含卡面标注的配置");
      x={...cfg.value,bank:x.bank,cues:x.cues};
    }
    if(x.bank!==defaults.bank||Object.keys(defaults).some(k=>!(k in x)))throw new Error("方案格式不完整，或模板库与本机不一致");
    cfg.value=await api("validate",{value:x});
    dirty();renderSetup();toast("已导入草稿，保存后生效");
  });
  $("exportSettings").onclick=()=>download("stronghold-scan.local.json",cfg.value);
  $("saveSettings").onclick=async()=>{
    const b=$("saveSettings");b.disabled=true;
    try{
      const value=await api("settings",{rev:state.info.settings.rev,value:cfg.value});
      state.info.settings=value;cfg.value=structuredClone(value.value);dirty(false);renderSetup();toast("识别配置已保存");
    }catch(e){failed(e)}finally{b.disabled=false}
  };
  if(cfg.tab==="rules")rulesPanel();
  if(cfg.tab==="roi")roiPanel();
  if(cfg.tab==="templates")templatesPanel().catch(failed);
  if(cfg.tab==="resources")assetsPanel();
}
function rulesPanel(){
  const v=cfg.value,f=state.info.features;
  $("panel").innerHTML=`<div class="two-col rules-grid">
    <div class="card"><h2>基础设置</h2>
    ${input("方案名称","configName",v.name)}
    <div class="field"><label for="hz">采样频率</label><div class="inline"><input id="sampleRate" type="range" min="1" max="30" step="0.5" value="${v.hz}"><input type="number" aria-label="每秒采样帧数" id="hz" min="1" max="30" step="0.5" value="${v.hz}"><small>帧/秒</small></div><small>只调整商店采样，建议从 10 帧/秒开始。不能超过录播帧率。</small></div>
    ${flag('templatesOnly','纯模板识别','优先使用卡面与字形模板。关闭后对未识别卡名调用本地 OCR。')}
    ${flag('compensate','叙拉古暗化补偿','补查隐匿特效下的小人，保留遮挡和方向冲突。',f.board)}
    ${flag('through','扫描到实测开战前','延长商店取帧窗口，覆盖整备最后几秒。',f.full)}
    ${flag('choices','开局与回合选择','检查复奏策略、悬赏与额外奖励。',f.full&&f.choices)}
    </div><div class="card"><h2>整备动作复查</h2>
    ${flag('moves','干员移动复查','比对前后姿态，追踪同名干员的部署与交换。',f.full)}
    ${flag('repair','补查短暂拖动','遇到蓝色地形或短暂遮挡时，额外取帧核对。',f.full)}
    ${flag('recheck','松手后复查','检查准备按钮、商店冻结和奖励弹窗后的状态。',f.full)}
    ${flag('dense','密集姿态取样','方向提示出现后多检查几帧，会增加处理时间。',f.full&&v.recheck)}
    ${flag('gear','物品追踪','核对物品栏、干员目标与穿戴效果。',f.full&&f.gear)}
    ${flag('itemSources','装备来源校验','结合购买、干员特质和盟约叠层。需启用物品追踪和松手后复查。',f.full&&v.gear&&v.recheck&&f.itemSources)}
    ${flag('boardCoordinates','换算棋盘坐标','仅用于已校准的整备视角。关闭时保留画面格号。',f.full)}
    </div></div>`;
  const named=$("panel").querySelector("[name=configName]");
  named.oninput=()=>{cfg.value.name=named.value;dirty()};
  for(const [a,b] of [["sampleRate","hz"],["hz","sampleRate"]])$(a).oninput=()=>{$(b).value=$(a).value;cfg.value.hz=+$(a).value;dirty()};
  $$("[data-flag]").forEach(el=>el.onchange=()=>{
    v[el.dataset.flag]=el.checked;
    if(!v.recheck)v.dense=false;
    if(!v.gear||!v.recheck)v.itemSources=false;
    dirty();rulesPanel();
  });
}
function assetsPanel(){
  $("panel").innerHTML=`<div class="card"><div class="line"><div class="inline"><h2>识别资源</h2>${pill(state.info.resources.filter(r=>r.ready).length+" 项已连接","green")}</div><button id="editManifest" class="button">${icon("edit")}编辑接入清单</button></div>
    <p class="description">识别器可以执行本机代码。为保护原片，资源路径由启动参数或工作区中的 desk.json 指定，修改后重启服务。</p>
    <table><thead><tr><th>类型</th><th>状态</th><th>本地路径</th></tr></thead><tbody>
    ${state.info.resources.map(r=>`<tr><td>${esc(r.name)}</td><td>${pill(r.ready?"可用":r.path?"未找到":"未配置",r.ready?"green":r.path?"gold":"")}</td><td class="mono path">${esc(r.path||"—")}</td></tr>`).join("")}
    </tbody></table></div>`;
  $("editManifest").onclick=()=>openManifest().catch(failed);
}
function roiPanel(){
  const s=state.info.sources.find(s=>s.id===(cfg.source||runForm.source))||state.info.sources[0];
  if(!s)return $("panel").innerHTML=empty("需要录播清单","请先在录播与扫描中添加片段");
  cfg.source=s.id;
  const g=s.games.find(g=>g.game===cfg.game)||s.games.find(g=>g.ready)||s.games[0];cfg.game=g.game;
  const r=g.rounds.find(r=>r.n===cfg.round)||g.rounds[0];cfg.round=r.n;
  const start=r.start, end=Math.max(start,r.end-.05);
  const t=clamp(cfg.shot??Math.min(start+1,end),start,end);
  $("panel").innerHTML=`<div class="two-col calibration"><div class="card">
    <div class="roi-select"><select id="sourceROI" aria-label="校准清单"></select><select id="gameROI" aria-label="校准对局"></select><select id="roundROI" aria-label="校准回合"></select></div>
    <div class="canvas-box"><canvas id="canvas" width="1728" height="1080" aria-label="拖动选择区域，角点缩放"></canvas><span class="overlay" id="roiMessage">正在载入原片…</span></div>
    <div class="inline"><button class="icon" id="beforeROI" aria-label="向前 0.1 秒">${icon('stepBack')}</button><input type="range" id="cursor" min="${start}" max="${end}" step=".01" value="${t}" aria-label="参考时间"><button class="icon" id="afterROI" aria-label="向后 0.1 秒">${icon('stepNext')}</button><code id="refTime">${stamp(t,true)}</code></div>
    </div><div class="card coords"><h2>识别区域</h2><p class="description">拖动框体移动，拖动角点缩放。数值使用 1728 × 1080 标准画面坐标。</p>
    <div id="areaKeys">${Object.entries(areaLabels).map(([k,n])=>`<button data-area="${k}" style="--area:${areaColors[k]}"><i></i>${n}</button>`).join("")}</div>
    <div id="bounds">${['左边界 X₁','上边界 Y₁','右边界 X₂','下边界 Y₂'].map((l,i)=>`<label class="field"><span>${l}</span><input type="number" min="0" max="${i%2?1080:1728}" data-coord="${i}"></label>`).join("")}</div>
    <div class="line"><small id="areaSize"></small><button id="resetArea" class="link">${icon("reload")}还原此区域</button></div>
    <div class="crop-box"><canvas id="crop" width="360" height="140"></canvas></div>
    <div class="line"><small>裁切预览</small><button id="roiExport" class="link">${icon("download")}导出坐标</button></div>
    </div></div>`;
  selected("sourceROI",state.info.sources.map(a=>[a.id,a.name]),s.id);
  selected("gameROI",s.games.map(a=>[a.game,"第 "+a.game+" 局"]),g.game);
  selected("roundROI",g.rounds.map(a=>[a.n,"第 "+a.n+" 回合"]),r.n);
  for(const name of ["source","game","round"])$(name+"ROI").onchange=e=>{
    cfg[name]=name==="source"?e.target.value:+e.target.value;
    if(name==="source")cfg.game=null;
    if(name!=="round")cfg.round=null;
    cfg.shot=null;roiPanel();
  };
  const cv=$("canvas"),ctx=cv.getContext("2d"),shot=new Image(),rx=cfg.value.roi;
  function draw(){
    if(cv!==$("canvas"))return;
    const key=cfg.roi;
    const rect=rx[key];
    $$("[data-area]").forEach(el=>el.classList.toggle("on",el.dataset.area===key));
    $$("[data-coord]").forEach(el=>{if(document.activeElement!==el)el.value=rect[+el.dataset.coord]});
    $("areaSize").textContent=(rect[2]-rect[0])+" × "+(rect[3]-rect[1])+" px";
    if(!shot.naturalWidth||!shot.complete)return;
    ctx.drawImage(shot,0,0);
    for(const k of Object.keys(areaLabels).sort((a,b)=>(a===key)-(b===key))){
      const [x,y,r,b]=rx[k],sel=k===key,color=areaColors[k];
      ctx.fillStyle=color+(sel?"27":"11");ctx.strokeStyle=color;ctx.lineWidth=sel?4:2;
      ctx.fillRect(x,y,r-x,b-y);ctx.strokeRect(x,y,r-x,b-y);
      if(k==="shop"){for(let i=1;i<6;i++)ctx.fillRect(x+(r-x)*i/6-1,y,2,b-y)}
      if(sel) {
        ctx.fillStyle=color;
        for(const cx of [x,r])for(const cy of [y,b])ctx.fillRect(cx-8,cy-8,16,16);
        const chipY=y>=46?y-44:y+5,chipX=Math.min(x,1598);
        ctx.fillRect(chipX,chipY,130,38);ctx.fillStyle="#13161b";ctx.font='bold 24px "Microsoft YaHei"';ctx.fillText(areaLabels[k],chipX+12,chipY+28);
      }
    }
    const [x,y,r,b]=rect,w=r-x,h=b-y,factor=Math.min(360/w,140/h,5);
    const mini=$('crop').getContext('2d');mini.clearRect(0,0,360,140);
    mini.drawImage(shot,x,y,w,h,(360-w*factor)/2,(140-h*factor)/2,w*factor,h*factor);
  }
  shot.onload=()=>{if(cv===$("canvas")){$("roiMessage").hidden=true;draw()}};
  shot.onerror=()=>{if(cv===$("canvas")){$("roiMessage").hidden=false;$("roiMessage").textContent="画面无法读取，请检查原片和宽高比"}};
  function refresh(){cfg.shot=+$("cursor").value;shot.src=frameURL(s.id,g.game,cfg.shot,'roi');$("refTime").textContent=stamp(cfg.shot,true)}
  draw();refresh();$("cursor").oninput=()=>{$("refTime").textContent=stamp(+$("cursor").value,true)};$("cursor").onchange=refresh;
  for(const [id,d] of [["beforeROI",-.1],["afterROI",.1]])$(id).onclick=()=>{$("cursor").value=clamp(+$("cursor").value+d,start,end);refresh()};
  if(state.info.resources.some(row=>row.key==="controls"&&row.ready)){
    $("roiExport").parentElement.insertAdjacentHTML("afterend",'<button id="useFrame" class="button">'+icon("focus")+'用这帧试匹配控件</button>');
    $("useFrame").onclick=()=>{cfg.tab="templates";renderSetup();$("setup").scrollTop=0};
  }
  $("resetArea").onclick=()=>{rx[cfg.roi]=[...state.info.defaults.roi[cfg.roi]];dirty();draw()};
  $("roiExport").onclick=()=>download("roi.local.json",rx);
  $$("[data-area]").forEach(b=>b.onclick=()=>{cfg.roi=b.dataset.area;draw()});
  const limit={anchor:[86,27],gold:[10,10],free:[62,30],shop:[144,45]};
  function bounded(k,rect,i,value){
    const size=limit[k][i%2];
    rect[i]=Math.round(i<2?clamp(value,0,rect[i+2]-size):clamp(value,rect[i-2]+size,i===2?1728:1080));
  }
  $$("[data-coord]").forEach(el=>el.onchange=()=>{
    bounded(cfg.roi,rx[cfg.roi],+el.dataset.coord,+el.value);el.value=rx[cfg.roi][+el.dataset.coord];dirty();draw();
  });
  const pos=e=>{const b=cv.getBoundingClientRect();return [Math.round((e.clientX-b.left)*1728/b.width),Math.round((e.clientY-b.top)*1080/b.height)]};
  let drag=null;
  cv.onpointerdown=e=>{
    const [x,y]=pos(e),dist=12*1728/cv.clientWidth;
    for(const k of [cfg.roi,...Object.keys(areaLabels).filter(a=>a!==cfg.roi)]){
      const rect=rx[k],[a,b,c,d]=rect;
      if(x<a-dist||x>c+dist||y<b-dist||y>d+dist)continue;
      const xi=Math.abs(x-a)<Math.abs(x-c)?0:2,yi=Math.abs(y-b)<Math.abs(y-d)?1:3;
      const corner=Math.abs(x-rect[xi])<=Math.min(dist,(c-a)/3)&&Math.abs(y-rect[yi])<=Math.min(dist,(d-b)/3);
      if(!corner&&(x<a||x>c||y<b||y>d))continue;
      cfg.roi=k;drag={x,y,rect:[...rect],corner,xi,yi};cv.setPointerCapture(e.pointerId);draw();return;
    }
  };
  cv.onpointermove=e=>{
    if(!drag)return;
    const [x,y]=pos(e),{rect,corner,xi,yi}=drag,changed=rect.slice();
    if(corner){
      bounded(cfg.roi,changed,xi,rect[xi]+x-drag.x);
      bounded(cfg.roi,changed,yi,rect[yi]+y-drag.y);
    }else{
      const dx=clamp(x-drag.x,-rect[0],1728-rect[2]),dy=clamp(y-drag.y,-rect[1],1080-rect[3]);
      changed.forEach((v,i)=>changed[i]=v+(i%2?dy:dx));
    }
    rx[cfg.roi]=changed;dirty();draw();
  };
  cv.onlostpointercapture=cv.onpointerup=cv.onpointercancel=()=>drag=null;
}

async function templatesPanel(){
  if(cfg.cues==null)cfg.cues=await api("library");
  if(cfg.tab!=="templates")return;
  if(!cfg.cues.length)return $("panel").innerHTML=empty("尚未连接控件库","在本机资源中确认控件模板后重新启动工作台。");
  const groups=[...new Set(cfg.cues.map(x=>x.group))];
  $("panel").innerHTML=`<div class="card template-card"><div class="line">
    <h2>控件模板 <small>· ${cfg.cues.length} 组</small></h2>
    <div class="inline"><label class="search">${icon("search")}<input type="search" id="findCue" value="${esc(cfg.query)}" placeholder="搜索控件"></label><select class="compact" id="cueGroup" aria-label="模板分类">${[[ "", "全部分类"],...groups.map(x=>[x,x])].map(([g,n])=>opt(g,n,cfg.group===g)).join("")}</select></div></div>
    <p class="description">点击样本可启用或停用。用取景框试匹配并从原片取样，或点加号导入同尺寸 PNG。参考控件不参与扫描。</p><div id="cueList"></div></div>`;
  $("findCue").oninput=e=>{cfg.query=e.target.value;listCues()};
  $("cueGroup").onchange=e=>{cfg.group=e.target.value;listCues()};
  listCues();
}
function listCues(){
  const cues=cfg.cues.filter(r=>(!cfg.group||cfg.group===r.group)&&(r.label+r.id+r.control).toLowerCase().includes(cfg.query.trim().toLowerCase()));
  $("cueList").innerHTML=cues.map(c=>{
    const v=cfg.value.cues[c.id]||{},score=v.threshold??c.threshold;
    const [x,y,right,b]=c.geometry[0];
    const samples=c.samples.map(s=>({...s,enabled:!(v.disabled||[]).includes(s.sha)})).concat(v.extra||[]);
    return `<div class="cue" data-cue="${c.id}">
      <div><h3>${esc(c.label)} ${c.live?'':pill('参考')}</h3><small>${esc(c.group)} · ${esc(c.scope)} · ${right-x} × ${b-y}</small></div>
      <div class="swatches">${samples.map((s,i)=>`<button class="sample" data-sample="${i}" aria-pressed="${s.enabled!==false}" title="${s.enabled===false?'已停用，点击启用':'已启用，点击停用'}"><img alt="样本 ${i+1}" src="data:image/png;base64,${esc(s.png)}"></button>`).join("")}
      <button class="button square" data-pick aria-label="试匹配并从原片取样" title="试匹配并从原片取样">${icon("focus")}</button>
      <button class="button square" data-plus title="添加同尺寸 PNG" aria-label="补充样本">${icon("plus")}</button></div>
      <div class="inline tuning"><input type="range" aria-label="${esc(c.label)}阈值" min=".5" max="1" step=".01" value="${score}"><code>${score.toFixed(2)}</code><button class="icon" data-reset title="恢复初始样本和阈值">${icon("reload")}</button></div>
    </div>`;
  }).join("")||empty("没有匹配的控件");
  $$("[data-cue]").forEach(row=>{
    const id=row.dataset.cue,c=cfg.cues.find(v=>v.id===id);
    const entry=()=>cfg.value.cues[id]??={};
    row.querySelector("input").oninput=e=>{
      entry().threshold=+e.target.value;row.querySelector("code").textContent=(+e.target.value).toFixed(2);dirty();
    };
    row.querySelector("[data-reset]").onclick=()=>{delete cfg.value.cues[id];dirty();listCues()};
    row.querySelector("[data-pick]").onclick=()=>inspectCue(c).catch(failed);
    row.querySelector("[data-plus]").onclick=()=>{
      const f=document.createElement("input");f.type="file";f.accept="image/png";
      f.onchange=async()=>{
        const file=f.files[0];if(!file)return;
        try{
          if(file.size>1048576||file.type!=="image/png")throw new Error("请选择小于 1 MB 的 PNG 图片");
          const data=await new Promise((yes,no)=>{const fr=new FileReader();fr.onload=()=>yes(fr.result.split(",")[1]);fr.onerror=no;fr.readAsDataURL(file)});
          await addSample(id,{enabled:true,png:data});
        }catch(e){failed(e)}
      };
      f.click();
    };
    $$("[data-sample]",row).forEach(b=>b.onclick=()=>{
      const i=+b.dataset.sample,v=entry();
      if(i<c.samples.length){
        const set=new Set(v.disabled||[]),sha=c.samples[i].sha;
        if(set.has(sha))set.delete(sha);else set.add(sha);v.disabled=[...set];
      }else{
        const sample=v.extra[i-c.samples.length];sample.enabled=sample.enabled===false;
      }
      dirty();listCues();
    });
  });
}
function keys(){
  modal("键盘快捷键",`<dl class="dl">${[["↑ ↓","切换上一条、下一条"],["空格","播放或暂停当前片段"],["← →","逐帧前后查看"],["T","定位到触发帧"],["Enter","确认并切换到下一条"],["X","排除候选"],["S","稍后再看并保留修改"],["Ctrl Z","撤销上一条复核"],["/","搜索队列"],["?","显示此帮助"]].map(([k,s])=>`<dt>${k.split(" ").map(l=>`<kbd>${l}</kbd>`).join("")}</dt><dd>${s}</dd>`).join("")}</dl><p>编辑文字时只使用输入框的快捷键。切换动作会在当前标签页暂存未提交的修改。</p>`);
}
$("keysBtn").onclick=keys;
window.addEventListener("keydown",e=>{
  if($("dialog").open||state.tab!=="review")return;
  if(e.key==="Escape"){$("player").classList.remove("enlarged");$("inbox").classList.remove("shown");e.target.blur?.();return}
  if(/INPUT|TEXTAREA|SELECT/.test(e.target.tagName)||e.isComposing||e.altKey)return;
  if(e.key==="?"||e.key==="/"){e.preventDefault();if(e.key==="?")keys();else{$("inbox").classList.add("shown");$("search").focus()}return}
  if(state.saving||e.repeat&&!["ArrowLeft","ArrowRight"].includes(e.key))return;
  if(e.ctrlKey||e.metaKey){if(e.key.toLowerCase()==="z"){e.preventDefault();undo()}return}
  if(!state.event)return;
  const k=e.key.length===1?e.key.toLowerCase():e.key;
  const actions={ArrowUp:()=>stepEvent(-1),ArrowDown:()=>stepEvent(1),ArrowLeft:()=>stepFrame(-1),ArrowRight:()=>stepFrame(1),
    " ":playback,Enter:()=>decide("keep"),s:()=>decide("later"),x:()=>decide("skip"),t:()=>gotoTime(state.event.time)};
  if(k==="Enter"&&e.target.tagName==="BUTTON"&&e.target.matches(":focus-visible"))return;
  if(Object.hasOwn(actions,k)){e.preventDefault();actions[k]()}
});
function go(tab,ensureBatch=true){
  if(state.tab!==tab)stopMedia();
  $("inbox").classList.remove("shown");
  if(tab==="scan"&&cfg.dirty)toast("识别配置有未保存的更改，新任务只使用已保存的方案");
  state.tab=tab;
  $$("[data-tab]").forEach(b=>{b.classList.toggle("current",b.dataset.tab===tab);$(b.dataset.tab).hidden=b.dataset.tab!==tab});
  $("exportBtn").disabled=!state.batch;
  $("hints").hidden=tab!=="review";$("keysBtn").disabled=tab!=="review";
  if(tab==="scan")renderScan();
  if(tab==="setup")renderSetup();
  if(tab==="review"){
    if(ensureBatch&&!state.batch&&state.info.batches.length)openBatch(state.info.batches[0].id).catch(failed);
    $("events").querySelector(".event.active")?.scrollIntoView({block:"nearest"});
    updateStats();
  }else $("footStatus").innerHTML=icon("lock")+"仅本机运行 · v"+esc(state.info.version);
}
window.addEventListener("beforeunload",e=>{if(cfg.dirty){e.preventDefault();e.returnValue=""}});
async function start(){
  await reloadState();
  $("connecting").hidden=true;
  runForm.mode=state.info.features.full?"full":"shop";pickSource();
  $$("[data-tab]").forEach(b=>b.onclick=()=>go(b.dataset.tab));
  if(state.info.batches.length){
    let last;
    try{last=sessionStorage.getItem("desk:batch")}catch{}
    go("review",false);
    await openBatch(state.info.batches.find(b=>b.id===last)?.id||state.info.batches[0].id);
  }else{
    state.list=[];choose(0);go("scan");
  }
  renderRuns();
  setInterval(()=>{if(runActive()||state.tab==="scan")poll()},2400);
}
start().catch(e=>{
  $("connecting").hidden=false;$("connecting").innerHTML=empty("工作台未能载入",e.message,'<button id="retryApp" class="button">重新加载</button>');
  $("retryApp").onclick=()=>location.reload();
});

function testFrames(){
  const list=[];
  if(cfg.source && cfg.shot!=null){
    list.push({label:"区域校准",source:cfg.source,game:cfg.game,t:cfg.shot});
  }
  if(state.event){
    list.push({label:"当前复核",source:state.batch.source,game:state.event.game,t:media.time});
  }
  if(!list.length){
    const src=currentSource(),game=src?.games.find(g=>g.ready);
    if(game)list.push({label:"首个片段",source:src.id,game:game.game,t:game.rounds[0].start});
  }
  return list;
}
async function inspectCue(cue,index=0){
  const refs=testFrames(),frame=refs[index];
  if(!frame)return toast("请先添加片段清单，在区域校准中选择画面",true);
  const choices=refs.map((r,i)=>[i,`${r.label} · 第 ${r.game} 局 · ${stamp(r.t,true)}`]);
  modal(cue.label+" · 从原片取样",`<div class="line sample-head">
    <select id="testFrame" aria-label="取样画面">${choices.map(([i,n])=>opt(i,n,i===index)).join("")}</select>
    <button class="link" id="changeRef">更换画面 ${icon('right')}</button></div>
    <div id="trial"><p>正在匹配当前配置…</p></div>`);
  const root=$("trial");
  $("testFrame").onchange=e=>inspectCue(cue,+e.target.value).catch(failed);
  $("changeRef").onclick=()=>{closeModal();cfg.tab="roi";renderSetup()};
  const value=cfg.value;
  const result=await api("inspect",{...frame,value,cue:cue.id});
  const image=new Image();
  image.src="data:image/png;base64,"+result.png;
  await image.decode();
  if(!root.isConnected||!$("dialog").open)return;
  const {score,threshold,point,reference,corner,width:w,height:h}=result;
  const badge=score==null?pill("无启用样本"):score>=threshold?pill("命中","green"):pill("未命中","gold");
  root.innerHTML=`<div class="line trial-info"><span>参考搜索区 · 最高分 <b class="mono">${score==null?"—":score.toFixed(3)}</b> / 阈值 <b class="mono">${threshold.toFixed(2)}</b></span>${badge}</div>
  <div class="trial-zone"><canvas id="sampleBox" tabindex="0" aria-label="选择样本位置，使用方向键微调"></canvas></div>
  <p>点选图中位置，方向键逐像素微调。这里按模板库的参考范围试匹配，跟随卡槽或锚点的控件在扫描时可能移动。</p>
  <div class="line"><div class="inline"><button class="link" id="atBest" ${score==null?"disabled":""}>最高分位置</button>
  <button class="link" id="atRef">初始位置</button></div><code id="samplePos"></code></div>
  <div class="line sample-check"><canvas id="newSample" width="${w}" height="${h}"></canvas><button class="button primary" id="commitSample">${icon("plus")}加入配置草稿</button></div>
  <small>将所选像素存为本地样本。保存配置后用于后续任务，导出方案也会包含这张小图。</small>`;
  const cv=$("sampleBox"),crop=$("newSample");
  const ctx=cv.getContext("2d"),snip=crop.getContext("2d");
  const zoom=Math.min(7,Math.max(1,Math.floor(Math.min(500/image.width,260/image.height))));
  cv.width=image.width*zoom;cv.height=image.height*zoom;ctx.imageSmoothingEnabled=false;
  const pos=[...point];
  function paint(x,y){
    pos[0]=clamp(Math.round(x),0,image.width-w);pos[1]=clamp(Math.round(y),0,image.height-h);
    const [l,t]=pos;
    ctx.drawImage(image,0,0,cv.width,cv.height);
    ctx.strokeStyle="#ffca54";ctx.lineWidth=2;
    ctx.strokeRect(l*zoom+1,t*zoom+1,w*zoom-2,h*zoom-2);
    snip.drawImage(image,l,t,w,h,0,0,w,h);
    $("samplePos").textContent=`(${l+corner[0]}, ${t+corner[1]}) · ${w} × ${h}`;
  }
  const offsets={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]};
  cv.onkeydown=e=>{
    if(!Object.hasOwn(offsets,e.key))return;
    e.preventDefault();const [dx,dy]=offsets[e.key];paint(pos[0]+dx,pos[1]+dy);
  };
  cv.onclick=e=>{
    const rect=cv.getBoundingClientRect();
    paint((e.clientX-rect.left)*image.width/rect.width-w/2,(e.clientY-rect.top)*image.height/rect.height-h/2);
    cv.focus();
  };
  $("atBest").onclick=()=>{paint(...point);cv.focus()};
  $("atRef").onclick=()=>{paint(...reference);cv.focus()};
  paint(...point);
  $("commitSample").onclick=async e=>{
    const b=e.currentTarget;b.disabled=true;
    try{
      const sample={enabled:true,png:crop.toDataURL("image/png").split(",")[1]};
      await addSample(cue.id,sample);
      closeModal();toast("已加入本机草稿，保存配置后生效");
    }catch(ex){failed(ex)}finally{b.disabled=false}
  };
}
async function addSample(id,sample){
  const current=cfg.value,test=structuredClone(current);
  const v=test.cues[id]??={},extra=v.extra??=[];
  if(extra.length>=8)throw new Error("每个控件最多补充 8 个样本");
  extra.push(sample);
  await api("validate",{value:test});
  if(cfg.value!==current||cfg.tab!=="templates")throw new Error("配置已切换，请重新添加样本");
  const destination=cfg.value.cues[id]??={};
  (destination.extra??=[]).push(sample);
  dirty();listCues();
}

async function openManifest(){
  const draft=await api("manifest");
  modal("编辑接入清单",`<p>填写本机路径。相对路径从启动命令所在目录解析。只下载本地文件，当前资源和任务保持不变。不要将含个人路径的清单公开。</p>
    <div class="sections" id="manifestTabs"><button data-part="resources">识别资源</button><button data-part="sources">录播清单</button><button data-part="batches">已有批次</button></div>
    <div id="manifestForm"></div>
    <div class="manifest-end line"><small>核对适配器来源后将文件放入工作区，重启生效。<br>工作台自动创建的清单和任务会单独载入。</small>
    <button class="button primary" id="getManifest">${icon('download')}下载 desk.json</button></div>`,true);
  const field=(k,label,value,placeholder="")=>`<label class="field">${esc(label)}<input data-key="${k}" value="${esc(value)}" placeholder="${esc(placeholder)}" autocomplete="off"></label>`;
  const idField=obj=>field("id","唯一编号",obj.id,"例如 review_1")+field("name","显示名称",obj.name);
  function section(part){
    $("modalError")?.remove();
    $$("[data-part]").forEach(b=>b.classList.toggle("on",b.dataset.part===part));
    const root=$("manifestForm");
    if(part==="resources"){
      root.innerHTML=`<div class="path-pairs">${state.info.resources.map(r=>field(r.key,r.name,draft.resources[r.key],r.key)).join("")}</div>
      <label class="field">额外录播目录，每行一个<textarea id="mediaRoots" rows="2" placeholder="local/videos">${esc(draft.mediaRoots.join("\n"))}</textarea></label>`;
      root.oninput=e=>{
        if(e.target.id==="mediaRoots")draft.mediaRoots=e.target.value.split(/\r?\n/).map(s=>s.trim()).filter(Boolean);
        else draft.resources[e.target.dataset.key]=e.target.value.trim();
      };
      return;
    }
    const source=part==="sources",items=draft[part],unit=source?"清单":"批次";
    root.innerHTML=`<p>${source?"每份录播清单是一份逐回合 JSONL 文件。编号仅允许字母、数字、连字符和下划线。":"将已有结果关联到对应清单。每个批次只填写整备时间线或商店目录其中一项。"}</p>${items.map((obj,i)=>`
    <div class="manifest-row" data-record="${i}">
      <div class="line"><h3>${unit} ${i+1}</h3><button class="link" data-remove="${i}">从草稿移除</button></div>
      <div class="path-pairs">${idField(obj)}</div>
      ${source?field("file","清单路径",obj.file,"local/jobs.jsonl"):`<div class="path-pairs">
      <label class="field">对应录播清单<select data-key="source">${opt("","请选择")}${draft.sources.map(s=>opt(s.id,s.name+" · "+s.id,s.id===obj.source)).join("")}</select></label>
      ${field("timeline","整备时间线",obj.timeline,"local/run/prep_timeline.all.jsonl")}
      ${field("shop","商店批次目录",obj.shop,"local/run")}
      ${field("snapshots","开场快照（可选）",obj.snapshots)}
      ${field("itemNotes","历史物品复核文件（可选）",obj.itemNotes)}</div>`}
    </div>`).join("")}<button class="button" id="addRecord">${icon("plus")}添加${unit}</button>`;
    root.oninput=e=>{
      const el=e.target;
      items[+el.closest("[data-record]").dataset.record][el.dataset.key]=el.value.trim();
    };
    root.querySelectorAll("[data-remove]").forEach(b=>b.onclick=()=>{items.splice(+b.dataset.remove,1);section(part)});
    $("addRecord").onclick=()=>{items.push({});section(part);root.querySelectorAll("[data-record]")[items.length-1]?.querySelector("input")?.focus()};
  }
  $$("[data-part]").forEach(b=>b.onclick=()=>section(b.dataset.part));
  $("getManifest").onclick=()=>{
    const ids=new Set(),batches=new Set();
    for(const [part,rows,seen] of [["sources",draft.sources,ids],["batches",draft.batches,batches]]){
      for(const [i,r] of rows.entries()){
        const error=message=>{section(part);failed(new Error("第 "+(i+1)+" 项"+message))};
        if(!r.name||!r.id||!/^[a-zA-Z0-9_-]{1,110}$/.test(r.id)||seen.has(r.id))return error("需要名称和合法的唯一编号");
        seen.add(r.id);
        if(part==="sources"&&!r.file)return error("缺少清单路径");
        if(part==="batches"&&(!ids.has(r.source)||!!r.shop===!!r.timeline))return error("需要有效的清单，且只填一个候选来源");
      }
    }
    const clean=row=>Object.fromEntries(Object.entries(row).filter(([,v])=>!!v));
    download("desk.json",{...draft,resources:clean(draft.resources),batches:draft.batches.map(clean)});
    closeModal();toast("已生成接入清单，保存到工作区并重启后生效");
  };
  section("resources");
}
