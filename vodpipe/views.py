"""Self-contained local calibration and review pages. In-memory only until explicit download."""
from __future__ import annotations
import base64
import json
from pathlib import Path
import cv2
from .io import save, load, records, field_id
from .scan import video
from .vision import canonical, ROI, config

CSS="""*{box-sizing:border-box}body{margin:0;background:#101417;color:#e8eeee;font:15px/1.6 system-ui,"Microsoft YaHei",sans-serif}
main{max-width:1360px;margin:auto;padding:0 24px 64px}header,section,nav{display:flex;gap:12px;align-items:center;flex-wrap:wrap}
header{padding:18px 0;border-bottom:1px solid #374246;margin-bottom:16px}h1{font-size:21px;letter-spacing:1px;margin:0 12px 0 0}
small,p,aside{color:#a0b1b7}strong{color:#85e9cb}button,a,select,input{color:#f0f4f6;background:#212a30;border:1px solid #405058;border-radius:7px;font:inherit;cursor:pointer;padding:6px 13px}button.good{background:#8ce1c6;border-color:#8ce1c6;color:#122924;font-weight:650}
button:hover{border-color:#95ebd0}button:disabled{opacity:.37;cursor:default}.push{margin-left:auto}
article{background:#171e23;border:1px solid #303d44;border-radius:12px;padding:16px;margin-top:16px}
article:focus-within{border-color:#78cdb0}em{font-style:normal;color:#f8c983}figure{margin:0;flex:1;min-width:290px}
img,canvas{width:100%;display:block;border-radius:6px}figcaption{font-size:14px;color:#b0bac0;padding:7px 0}
input{width:145px}nav{position:sticky;top:0;z-index:2;background:#101417;padding:12px 0}
h2{font-size:18px;margin:4px 0 12px}canvas{touch-action:none;cursor:crosshair}label{display:flex;align-items:center;gap:7px}
code{font-family:Consolas,monospace;color:#b1e7dc}b{font-size:16px}#pending{accent-color:#85e9cb;width:17px;height:17px}
"""
JS="""const $=s=>document.querySelector(s), el=(t,v)=>{let a=document.createElement(t);if(v!=null)a.textContent=v;return a};
function download(name,data){let a=el('a');a.download=name;const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));a.href=url;a.click();setTimeout(()=>URL.revokeObjectURL(url),1200)}
"""
def page(path,title,body,data,script,css=CSS):
    raw=json.dumps(data,ensure_ascii=False,separators=(",",":")).replace("<",r"\u003c")
    save(path,f'<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">'
         '<meta name="viewport" content="width=device-width,initial-scale=1">'
         '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; '
         'style-src \'unsafe-inline\'; script-src \'unsafe-inline\'; connect-src \'none\'">'
         f'<title>{title}</title><style>{css}</style></head><body><main>{body}</main>'
         f'<script>const D={raw};\n{JS}\n{script}</script></body></html>')


def jpeg(im):
    ok,raw=cv2.imencode(".jpg",im,[cv2.IMWRITE_JPEG_QUALITY,87])
    if not ok:
        raise ValueError("Unable to encode local evidence")
    return "data:image/jpeg;base64,"+base64.b64encode(raw).decode()


def seek(cap,t):
    frame=round(t*cap.get(cv2.CAP_PROP_FPS))
    cap.set(cv2.CAP_PROP_POS_FRAMES,frame)
    ok,bgr=cap.read()
    if not ok or abs(cap.get(cv2.CAP_PROP_POS_FRAMES)-frame-1)>.1:
        raise ValueError(f"Missing video frame at {t}")
    return canonical(bgr)


def calibrate(job,path,t,roi=None):
    cap=video(job["video"])
    at=t if t is not None else job["start"]+1
    if not (job["start"]<=at<job["end"]):
        raise ValueError("Select a timestamp inside this round")
    try:
        img=jpeg(seek(cap,at))
    finally:
        cap.release()
    page(path,"校准商店区域","""
<header><h1>校准商店区域</h1><strong id=where></strong><button class=push id=reset>恢复初始框</button>
<button id=export class=good>下载布局 JSON</button></header>
<section><select id=sel></select><code id=readout></code></section>
<p>先选区域，在框内拖动可平移，拖右下角调整大小，也可从空白处重新拉框。商店按最多六格画，往左预留两格。等级框覆盖整条 LEVEL 可能出现的位置。</p>
<canvas id=sheet width=1728 height=1080></canvas>""",
         dict(image=img,profile=config(roi or ROI),n=job["round"],g=job["game"],t=at),r"""
const canvas=$('#sheet'),ctx=canvas.getContext('2d'),sel=$('#sel'),img=new Image();
const profile=JSON.parse(JSON.stringify(D.profile)), keys=Object.keys(profile);
const titles={shop:"商店 · 六格范围",free:"免费刷新",gold:"金币",anchor:"等级搜索区"};
let drag=null; for(let key of keys)sel.add(new Option(titles[key],key));sel.value='shop';
$('#where').textContent='第 '+D.g+' 局  ·  R'+D.n+'  ·  '+D.t.toFixed(2)+' 秒';
function paint(){
 ctx.drawImage(img,0,0);ctx.font='bold 21px system-ui';
 for(const k of [...keys.filter(x=>x!=sel.value),sel.value]){
   const [x,y,r,b]=profile[k];let active=k===sel.value;let c=active?'#82f4ca':'#ffce85';
   ctx.strokeStyle=c;ctx.lineWidth=active?4:2;ctx.strokeRect(x,y,r-x,b-y);
   ctx.fillStyle='#0a121ce0';let l=Math.min(x,1510),t=Math.max(1,y-35);ctx.fillRect(l,t,ctx.measureText(titles[k]).width+20,32);
   ctx.fillStyle=c;ctx.fillText(titles[k],l+10,t+24);
   if(active)ctx.fillRect(r-9,b-9,18,18)
 }
 $('#readout').textContent=profile[sel.value].join('  /  ');
}
function point(e){const b=canvas.getBoundingClientRect();return [Math.round(1728*(e.clientX-b.left)/b.width),Math.round(1080*(e.clientY-b.top)/b.height)]}
const bound=(x,b)=>Math.max(0,Math.min(b,x));
canvas.onpointerdown=e=>{let [x,y]=point(e),rect=profile[sel.value].slice(),[l,t,r,b]=rect;
 let mode=Math.hypot(x-r,y-b)<19?'resize':x>l&&x<r&&y>t&&y<b?'move':'new';
 drag={x,y,rect,mode};canvas.setPointerCapture(e.pointerId)};
canvas.onpointermove=e=>{if(!drag)return;let [x,y]=point(e);x=bound(x,1728);y=bound(y,1080);
 const [l,t,r,b]=drag.rect;let dx=x-drag.x,dy=y-drag.y;
 if(drag.mode==='move'){dx=Math.min(1728-r,Math.max(-l,dx));dy=Math.min(1080-b,Math.max(-t,dy));profile[sel.value]=[l+dx,t+dy,r+dx,b+dy]}
 else {let a=drag.mode==='new'?drag.x:l,z=drag.mode==='new'?drag.y:t;profile[sel.value]=[Math.min(a,x),Math.min(z,y),Math.max(a,x),Math.max(z,y)]}paint()};
canvas.onpointerup=canvas.onpointercancel=()=>{drag=null};
sel.onchange=paint;img.onload=paint;img.src=D.image;
$('#reset').onclick=()=>{profile[sel.value]=D.profile[sel.value].slice();paint()};
$('#export').onclick=()=>{let min={shop:[144,45],gold:[10,10],free:[62,30],anchor:[86,27]};
 for(const [k,[x,y,r,b]] of Object.entries(profile))if(r-x<min[k][0]||b-y<min[k][1])return alert(titles[k]+'区域太小');
 download('shop-layout.local.json',profile)};
""")


def review(jobs,out,roi=None):
    events=records(out/"candidates.jsonl")
    idx={(x["game"],x["round"]):x for x in jobs}
    audit_path=out/"audit.json"
    audit=json.loads(load(audit_path)) if audit_path.exists() else {}
    digest=field_id(events)
    if audit.get("candidates_digest")!=digest:
        audit={}
    images={}
    cap,source=None,None
    x,y,r,b=(roi or ROI)["shop"]
    try:
        for e in events:
            job=idx[e["game"],e["round"]]
            if job["source"]!=e["source"]:
                raise ValueError("Catalog and scan source differ")
            if source!=job["video"]:
                if cap is not None:
                    cap.release()
                source=job["video"]
                cap=video(source)
            for t in (e["before_s"],e["after_s"]):
                key=e["source"]+"-"+str(round(t*1000))
                if key in images:
                    continue
                frame=seek(cap,t)
                strip=frame[min(y,675)-12 if min(y,675)>12 else 0:max(b,1032),max(0,min(181,x-175)):max(r,1660)]
                images[key]=jpeg(cv2.resize(strip,(930,round(930*strip.shape[0]/strip.shape[1])),interpolation=cv2.INTER_AREA))
    finally:
        if cap is not None:
            cap.release()
    page(out/"review.html","录播动作校对","""
<header><h1>录播动作校对</h1><strong id=progress></strong><small>本地预览 · 不改写工作台存档</small></header>
<nav><select id=filter><option value=flag>只看疑点</option><option value=all>全部候选</option><option value=todo>尚未核对</option></select>
<select id=round></select><button id=read>载入校对文件</button><input hidden id=upload type=file accept=".json">
<button id=save class="push good">下载校对文件</button></nav>
<aside id=notice></aside><p>槽位按画面从左起第 1 格计。左右图为动作前后，点击「确认」只记录你选中的动作。关闭页面前请下载校对文件。</p>
<div id=cards></div>""",
         dict(events=events,images=images,audit=audit,hash=digest),r"""
const names={buy:'购买',refresh:'刷新',upgrade:'升本',freeze:'冻结',unfreeze:'解冻',uncertain:'待判断'};
const hints={interrupted_view:'中间画面被遮挡',cost_unverified:'花费待核对',unreadable_card:'卡名待核对',
 capacity_warning:'容量已满，复核卡种和成交证据',
 order_unknown:'同帧多次购买，顺序待查',unknown_payment:'刷新费用待核对',missed_level:'可能连续升本',multi_change:'同帧多处变化',
 payment_conflict:'金币和免费次数同时减少',conflicting_changes:'卡面同时变化',order_or_slot:'与工作台的顺序或卡槽不同',count_mismatch:'该回合动作次数不同'};
const filter=$('#filter'),scope=$('#round'),box=$('#cards'),attention=D.audit.attention||{};
let changes={},dirty=false;
const warn=e=>[...e.flags,attention[e.id]].filter(Boolean),code=e=>e.game+'/'+e.round;
let issues=D.events.filter(e=>warn(e).length).length;
if(!issues)filter.value="all";
filter.options[0].textContent+='  '+issues;
scope.add(new Option('所有回合',''));
for(let k of new Set(D.events.map(code)))scope.add(new Option('第 '+k.split('/')[0]+' 局 · R'+k.split('/')[1],k));
const discrepancies=(D.audit.rounds||[]).filter(r=>r.differences.length);
$('#notice').textContent=discrepancies.map(r=>'R'+r.round+'  '+r.differences.map(k=>names[k]+'  视频 '+(r.seen[k]||0)+' 次 / 工作台 '+(r.studio[k]||0)+' 次'+(k==='buy'?'，核对顺序和卡槽':'')).join('，')).join('　');
function stats(){$('#progress').textContent='已处理 '+D.events.filter(e=>changes[e.id]?.choice).length+' / '+D.events.length}
function show(){stats();box.replaceChildren();
 for(let e of D.events){
  let edit=changes[e.id]||{},w=warn(e);
  if((filter.value==='flag'&&!w.length)||(filter.value==='todo'&&edit.choice)||(scope.value&&scope.value!==code(e)))continue;
  let a=el('article');a.append(el('h2','第 '+e.game+' 局  ·  R'+e.round+'　'+names[e.action]+' '+(e.name||'')+'　'+(e.t_s/60|0)+':'+(e.t_s%60).toFixed(1).padStart(4,'0')));
  let s=el('section');a.append(s);
  for(let k of ['before','after']){
   let f=el('figure'),im=el('img'),t=e[k+'_s'],q=e[k];im.loading='lazy';im.src=D.images[e.source+'-'+Math.round(t*1000)];
   let tag=el('figcaption',(k==='before'?'操作前':'操作后')+'　'+t.toFixed(2)+' s　'+(q.gold??'—')+' 金　'+(q.level??'—')+' 本');
   f.append(im,tag);s.append(f);
  }
  const proof=e.proof?.trigger;
  if(e.capacity){
    const limit={roster_full:'干员已满',equipment_full:'装备已满',reserve_full:'整备区已达上限'};
    a.append(el('p','提示栏　'+(limit[e.capacity]||'容量类型未辨明')+'。请结合卡种和入手证据核对。'));
  }
  if(proof?.changed_slots){
    const delta=v=>v==null?'待核对':v>0?'+'+v:String(v);
    a.append(el('p','商品更新第 '+proof.changed_slots.map(i=>i+1).join('、')+' 格　金币 '+delta(proof.gold_delta)+'　免费次数 '+delta(proof.free_delta)+'　'+(proof.matched?'支付与换卡吻合':'需要复核')));
  }else if(proof?.button!==undefined){
    a.append(el('p',proof.button?'冻结按钮前后切换':'按卡底雪花判断'));
  }
  let controls=el('section');a.append(controls);
  let type=el('select'),slot=el('select'),name=el('input'),pay=el('select'),ok=el('button','确认'),skip=el('button','排除'),undo=el('button','还原'),badge=el('strong');
  for(let [key,val] of Object.entries(names))type.add(new Option(val,key));type.value=edit.action||e.action;
  for(let j=0;j<e.shop.length;j++)slot.add(new Option('第 '+(j+1)+' 格',j));slot.value=String(edit.slot??e.slot??0);
  for(let [id,v] of [['unknown','费用待定'],['free','免费刷新'],['paid','付费刷新']])pay.add(new Option(v,id));pay.value=edit.payment||e.payment||'unknown';
  name.value=edit.name||e.name||'';name.placeholder='卡名';ok.className='good';
  function refresh(){slot.hidden=name.hidden=type.value!=='buy';pay.hidden=type.value!=='refresh';badge.textContent=({keep:'已确认',skip:'已排除'})[changes[e.id]?.choice]||'';stats()}
  function reset(){delete changes[e.id];dirty=true;refresh()}
  slot.onchange=()=>{let v=e.shop[+slot.value];name.value=v&&v!=='#'?v:'';reset()};
  type.onchange=pay.onchange=name.oninput=reset;
  ok.onclick=()=>{if(type.value==='uncertain'||(type.value==='buy'&&!name.value.trim())||(type.value==='refresh'&&pay.value==='unknown'))return alert('请补全动作信息。');
    changes[e.id]={choice:'keep',action:type.value,slot:+slot.value,name:name.value.trim(),payment:pay.value};dirty=true;refresh()};
  skip.onclick=()=>{changes[e.id]={choice:'skip'};dirty=true;refresh()};
  undo.onclick=()=>{reset();show()};
  controls.append(type,slot,name,pay,ok,skip,undo,badge,el('em',w.map(v=>hints[v]||v).join(' · ')));refresh();box.append(a)
 }
 if(!box.children.length)box.append(el('p','当前筛选没有候选。'));
}
filter.onchange=scope.onchange=show;
$('#save').onclick=()=>{download('review-'+D.hash.slice(0,10)+'.local.json',{digest:D.hash,changes});dirty=false};
$('#read').onclick=()=>$('#upload').click();
$('#upload').onchange=async e=>{try{let obj=JSON.parse(await e.target.files[0].text());if(obj.digest!==D.hash||!obj.changes)throw Error();if(dirty&&!confirm('替换当前未下载的修改？'))return;changes=obj.changes;dirty=false;show()}catch{alert('校对文件不属于这个批次。')}};
window.onbeforeunload=e=>{if(dirty){e.preventDefault();e.returnValue=''}};show();
""")
