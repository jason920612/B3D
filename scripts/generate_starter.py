"""Generate a portable, deterministic B3D welcome scene. No bpy required."""
import json
from math import cos, sin, tau, pi, sqrt
from pathlib import Path
from random import Random

rng = Random(351)
meshes = {}
palette = dict(
    Fog='#addbe0', Ocean='#087486', Tide='#00a5ba', Bay='#37d1c7', Foam='#d3fff4',
    Cloud='#fffae3', Salt='#F8F1D5', Poppy='#da2918', Rose='#af2118', Iron='#163348',
    Brass='#ffb441', Lamp='#ffe289', Dusk='#28546a', Bark='#97542f', Cedar='#237969',
    Spruce='#309b75', Leaf='#8bbd48', Moss='#a7cd57', Grass='#72a340', Sand='#eac888',
    Slate='#657688', Granite='#99a59e', Shale='#495b6a', Chalk='#ccc6b5')
group = 'Sea'

def solid(c, rings, cap=True):
    v, f = meshes.setdefault((group,c), ([],[]))
    n = len(rings[0])
    b = len(v)
    for row in rings:
        v.extend([[round(k,4) for k in p] for p in row])
    if cap:
        f.append(list(range(b+n-1,b-1,-1)))
    for layer in range(len(rings)-1):
        z = b+layer*n
        for j in range(n):
            a, k = z+j, z+(j+1)%n
            f.append([a,k,k+n,a+n])
    if cap:
        f.append(list(range(len(v)-n,len(v))))

def cone(c,x,y,z,h,r,t=None,n=24,sy=1):
    solid(c, [[(x+w*cos(a*tau/n),y+sy*w*sin(a*tau/n),zz) for a in range(n)]
              for zz,w in ((z,r),(z+h,r if t is None else t))])

def box(c,x,y,z,w,d,h,a=0):
    solid(c,[[(x+i*w*cos(a)-j*d*sin(a), y+i*w*sin(a)+j*d*cos(a),zz)
         for i,j in [(-.5,-.5),(.5,-.5),(.5,.5),(-.5,.5)]] for zz in (z,z+h)])

def arc(c,x,y,z,r,w,h,start,end,n):
    solid(c,[[(x+s*cos(a),y+s*sin(a),zz) for s,zz in
        [(r-w,z),(r-w,z+h),(r+w,z+h),(r+w,z)]] for a in
        [start+(end-start)*i/n for i in range(n+1)]],cap=end-start<tau)

box('Fog',0,0,-.55,100,100,.1)
cone('Ocean',0,0,-.45,.42,4.37,4.47,96)
cone('Tide',0,0,-.03,.055,4.47,4.46,96)
cone('Bay',-.08,.25,.026,.008,3.12,n=64,sy=.91)
for r,start,span in [(3.6,2,.7),(3.9,2.95,.72),(3.6,4.5,.4),(4.12,5.65,.47),
                     (2.94,.34,.84),(2.84,3.36,.76),(2.68,5,.55),(4,.06,.36),(3.35,3.5,.44)]:
    arc('Foam',0,0,.038,r,.016,.005,start,start+span,12)
for i in range(64):
    r,a=rng.uniform(2.7,4.28),rng.random()*tau
    box('Foam',r*cos(a),r*sin(a),.048,rng.uniform(.06,.32),.028,.006,.38)

group='Cliff'
cone('Sand',0,.32,.032,.27,2.62,2.51,20,.85)
cone('Slate',0,.43,.22,.84,2.42,2.08,18,.78)
cone('Grass',0,.43,1.03,.16,2.16,2.12,18,.78)
cone('Moss',0,.43,1.19,.08,2.12,2.04,18,.78)
def rock(x,y,z,r,h):
    n=rng.choice([5,6,7])
    az=[(a+rng.uniform(-.19,.19))*tau/n for a in range(n)]
    solid(rng.choice(['Slate','Granite','Chalk','Shale']),
          [[(x+r*w*cos(a)+dx,y+r*w*sin(a),z+j*h+.08*w*h*sin(a)) for a in az]
           for j,w,dx in [(0,.89,0),(.49,1,.03),(.93,.63,.08),(1,.19,.10)]])
for i in range(26):
    a=i*tau/26
    rock(2.2*cos(a),.43+1.68*sin(a),.15,rng.uniform(.28,.54),rng.uniform(.45,1.1))
for i in range(29):
    a=rng.random()*tau
    r=rng.uniform(2.52,3.15)
    rock(r*cos(a),.27+.81*r*sin(a),-.06,rng.uniform(.12,.31),rng.uniform(.23,.53))

group='Forest'
for x,y,h in [(-1.58,.59,1.35),(-1.36,-.24,.96),(-1.08,1.4,1.68),(-.55,1.55,1.42),
              (.85,1.5,1.54),(1.32,1.1,1.24),(1.75,.42,.95),(-.93,-.72,.67)]:
    cone('Bark',x,y,1.24,.4,.064,n=7)
    for j in range(3):
        cone(['Cedar','Spruce','Leaf'][j],x,y,1.26+h*(.15+j*.205),.46*h,
             h*(.244-.04*j),.01,8)
for i in range(46):
    a=rng.random()*tau
    x,y=1.83*cos(a),.43+1.35*sin(a)
    cone(rng.choice(['Leaf','Grass','Cedar']),x,y,1.24,rng.uniform(.15,.34),.12,.012,5)

group='Keeper'
box('Salt',1.05,.02,1.25,1.05,.98,.75)
solid('Poppy',[[(x,y,2+z) for y,z in [(-.62,-.06),(.65,-.06),(.02,.37)]]
              for x in [.41,1.71]])
box('Iron',.85,-.49,1.27,.25,.05,.46)
box('Lamp',1.27,-.488,1.54,.28,.06,.23)
box('Iron',1.27,-.53,1.54,.025,.04,.23)
box('Salt',1.36,.22,2.05,.17,.19,.38)
box('Iron',1.36,.22,2.43,.21,.23,.055)

group='Beacon'
x,y=-.26,.25
for c,z,h,r,t in [('Iron',1.25,.17,.86,.86),('Salt',1.42,.12,.8,.8),
 ('Poppy',1.54,.66,.74,.69),('Salt',2.2,.68,.69,.64),('Poppy',2.88,.68,.64,.59),
 ('Salt',3.56,.72,.59,.54),('Poppy',4.28,.29,.54,.52),
 ('Iron',4.57,.18,.57,.81),('Iron',4.75,.08,.85,.85),('Brass',4.83,.038,.84,.84),
 ('Iron',4.868,.14,.54,.54),('Lamp',5.008,.67,.48,.48),
 ('Iron',5.678,.11,.58,.58),('Rose',5.788,.06,.69,.69),('Poppy',5.848,.39,.69,.12),
 ('Brass',6.238,.11,.115,.115),('Iron',6.348,.34,.032,.018)]:
    cone(c,x,y,z,h,r,t,32)
for i in range(18):
    a=i*tau/18
    cone('Iron',x+.79*cos(a),y+.79*sin(a),4.86,.34,.021,n=6)
    if i%2==0:
        cone('Iron',x+.476*cos(a),y+.476*sin(a),4.97,.75,.034,n=7)
arc('Iron',x,y,5.18,.79,.026,.047,0,tau,36)
arc('Iron',x,y,5.00,.79,.015,.025,0,tau,36)
for z,r in [(2.37,.664),(3.76,.56)]:
    for i in range(6):
        a=i*tau/6
        for c,d,w,h,zz in [('Iron',.013,.205,.32,z),('Dusk',.048,.15,.255,z+.03),
                            ('Salt',.032,.26,.045,z-.035)]:
            box(c,x+(r+d)*cos(a),y+(r+d)*sin(a),zz,.063,w,h,a)
box('Iron',x,y-.72,1.47,.32,.11,.56)
box('Bark',x,y-.784,1.49,.244,.03,.49)
box('Brass',x+.06,y-.808,1.7,.032,.022,.038)
for i in range(3):
    box('Sand',x,y-.89-i*.113,1.265,.41,.126,.24-.077*i)
for i in range(6):
    box('Sand',.05+i*.153,-.68,1.268,.125,.165,.018)
group='Dinghy'
x,y=1.54,-2.88
solid('Poppy',[[(x+i*s,y+j*s,z) for i,j in [(-.65,-.21),(.34,-.27),(.76,0),(.34,.27),(-.65,.21)]]
             for s,z in [(.74,.023),(1,.23)]])
cone('Bark',x,y,.23,1.14,.028,n=7)
for c,l,r,h in [('Cloud',-.53,-.05,1.32),('Brass',.05,.57,1.17)]:
    peak=r if r<0 else l
    solid(c,[[(x+l,yy,.36),(x+peak,yy,h),(x+r,yy,.36)] for yy in [y-.012,y+.012]])
box('Poppy',x-.12,y,1.32,.255,.03,.102)
group='Gulls'
for x,y,z,s in [(-2.34,-.25,4.57,.49),(-2.89,-.34,4.17,.32),(1.47,.72,5.28,.38),(2.18,.62,4.95,.28)]:
    for direction in (-1,1):
        solid('Cloud',[[(x+direction*dx*s,y+w*s,z+(dy+h)*s) for w,h in
                  [(-.11,0),(.11,0),(.11,.067),(-.11,.067)][::direction]]
                  for dx,dy in [(0,0),(.48,.34),(1,.26)]])
steps=[]
def emit(op,**p):
    steps.append(dict(operation=op,parameters=p))
used=set()
for (g,c),(v,f) in meshes.items():
    name=g+'_'+c
    emit('mesh.data',name=name,vertices=v,faces=f)
    if c in used:
        emit('material.assign',name=name,material=c)
    else:
        args=dict(emission='#ffab27',emission_strength=4) if c=='Lamp' else {}
        emit('material.create',name=c,object=name,color=palette[c],roughness=.55,**args)
        used.add(c)
emit('camera.create',name='Postcard',location=[8,-15,11.8],target=[0,0,2.05],type='ORTHO',ortho_scale=12.75)
emit('world.background',color='#dbeaff',strength=.48)
emit('light.create',name='Morning',type='AREA',location=[-4,-6,11],target=[0,0,1],energy=1330,size=4.5,color='#ffe3bf')
emit('light.create',name='Rim',type='AREA',location=[4,2,8],target=[0,0,2],energy=800,size=4,color='#fff4d6')
emit('render.image',angle='camera',width=880,height=660,samples=12)
dest=Path(__file__).resolve().parents[1]/'examples/start/lighthouse.json'
dest.parent.mkdir(exist_ok=True)
dest.write_text(json.dumps(steps,separators=(',',':'))+'\n',encoding='utf-8')

