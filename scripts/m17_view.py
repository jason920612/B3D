"""從原生 dock_tick 的已提交幾何製作可離線逐格檢查的回放。"""
import json


def save_view(path, frames):
    trace = [{"tick": w["tick"], "pos": w["position_m"], "stage": w["stage"],
              "events": [e["kind"] for e in w["events"]],
              "objects": w["solids"] + w["decor"], "water": w["systems"]["tank"]["level_m"],
              "height": w["systems"]["fender"]["height"], "digest": w["digest"]}
             for w in frames]
    path.write_text(PAGE.replace("DATA17", json.dumps(trace, separators=(",", ":")).replace("<", "\\u003c")),
                    encoding="utf8")


PAGE = """<!doctype html><html lang=zh-Hant><meta charset=utf-8>
<title>碼頭支線逐格回放</title><style>
body{font:17px system-ui;background:#0b2832;color:#ecf7f7;max-width:1060px;margin:3vw auto;padding:1em}
h1{font-size:26px;margin:.5em 0}canvas{width:100%;border-radius:16px}section{display:flex;gap:1em;align-items:center}
input{flex:1;accent-color:#fea753}button{font:inherit;padding:.35em 1em;border:0;border-radius:7px;background:#ffcc88}
code{font-size:13px;overflow-wrap:anywhere;color:#9ccbc7}</style>
<h1>碼頭支線逐格回放</h1>
<canvas width=1200 height=580></canvas><section><button>播放</button>
<input type=range min=0 value=0 aria-label=選取步><output></output></section>
<p></p><code></code><script>
const rows=DATA17, $=s=>document.querySelector(s), c=$('canvas').getContext('2d'), meter=$('input');
meter.max=rows.length-1;
const project=(x,y,z)=>[588+91*(x+5.7)-40*(y-31),330+24*(x+5.7)+41*(y-31)-100*z];
function face(p,fill,alpha=1) {
  c.beginPath(); for(const pt of p)c.lineTo(...pt); c.closePath();
  c.globalAlpha=alpha;c.fillStyle=fill;c.fill();c.globalAlpha=1;
}
function box(o) {
  let [x,y,z]=o.center,[a,b,d]=o.size.map(v=>v/2), color='#'+o.color.toString(16).padStart(6,'0');
  function plane(h){return [[-a,-b],[a,-b],[a,b],[-a,b]].map(([u,v])=>project(x+u,y+v,z+h));}
  let t=plane(d),k=plane(-d);
  for(let i of [1,2]) {let q=[t[i],k[i],k[i+1],t[i+1]];face(q,color);face(q,'#062438',i===1?.16:.35)}
  face(t,color);
}
function paint() {
  const w=rows[+meter.value];
  c.fillStyle='#154858';c.fillRect(0,0,1200,580);
  for(let i=0;i<20;i++)box({center:[-10+i*.48,30.5,-.11],size:[.47,6.6,.18],color:0xbc9063});
  const objects=w.objects.concat([{center:[w.pos[0],w.pos[1],.72],size:[.42,.42,1.44],color:0xffcb47},
    {center:[w.pos[0],w.pos[1],1.61],size:[.31,.31,.33],color:0xfff5d6}]);
  for(let o of objects.sort((a,b)=>project(...a.center,0)[1]-project(...b.center,0)[1]))box(o);
  c.font='bold 22px system-ui';c.fillStyle='#fff';
  c.fillText(['靠近木柵','木柵斷開，繞過木板','穿過帆布','壓縮護舷','開閘注水','浮標訊號已觸發'][w.stage],35,48);
  c.font='18px system-ui';c.fillText(w.events.join(' · '),35,82);
  $('output').textContent='tick '+w.tick+' / '+rows.length;
  $('p').textContent='水位 '+w.water.toFixed(3)+' m　　護舷高度 '+w.height.toFixed(3)+' m';
  $('code').textContent=w.digest;
}
let timer;
function pause(){clearInterval(timer);timer=null;$('button').textContent='播放';}
$('button').onclick=()=>{if(timer)return pause();if(+meter.value===rows.length-1)meter.value=0;
  $('button').textContent='暫停';timer=setInterval(()=>{meter.value=+meter.value+1;paint();
  if(+meter.value===rows.length-1)pause()},70)};
meter.oninput=()=>{pause();paint()};paint();
</script></html>"""
