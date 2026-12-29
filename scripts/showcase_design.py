"""Geometry recipe for the Pulse tabletop sculpture. No Blender dependency."""
from math import sin, cos, pi, tau

# Ball centres, drum faces, natural period (frames) and phase after impact.
STATIONS = [
    (-2.31, .00, 1.02, 32, 12, 'Papaya'),
    (-.80, -.18, 1.59, 48, 25, 'Persimmon'),
    (.80, -.18, 1.18, 32, 18, 'Lagoon'),
    (2.40, .00, 1.35, 24,  4, 'Carmine'),
]
RADIUS = .385
GRAVITY = 4.36
COLORS = {
    'Lagoon': ('#0CAFA6', .24, .12), 'Midnight': ('#12343B', .28, .23),
    'Persimmon': ('#ED452D', .2, .08), 'Papaya': ('#FFAD10', .22, .14),
    'Carmine': ('#E93253', .21, .09), 'Bone': ('#FFEAC2', .29, .03),
    'Brass': ('#F1AF48', .24, .79), 'Ink': ('#092930', .52, .01),
    'Verde': ('#097C78', .27, .2), 'Frost': ('#94E3CF', .29, .11),
    'Set': ('#355862', .67, 0)
}


def simulation():
    bodies = []
    for i, (x,y,h,frames,phase,c) in enumerate(STATIONS):
        v = GRAVITY*frames/48
        t = phase/24
        bodies.append(dict(name=f'Orb-{i+1}', position=[x,y,h+RADIUS+v*t-GRAVITY*t*t/2],
                           velocity=[0.,0.,v-GRAVITY*t], floor=h, radius=RADIUS,
                           color=COLORS[c][0],restitution=1.,damping=0.))
    return dict(fps=24,start=1,end=96,checkpoint_every=24,solver='ballistic',
                gravity=[0,0,-GRAVITY],floor=0.,seed=77,bodies=bodies)


class Part:
    def __init__(self,name,finish,location=None):
        self.name,self.finish,self.loc = name,finish,location
        self.v,self.f = [], []

    def surface(self, rings, closed=False):
        start = len(self.v)
        n = len(rings[0])
        self.v.extend([[round(z,5) for z in p] for row in rings for p in row])
        for j in range(len(rings)-int(not closed)):
            a = start + j*n
            b = start + ((j+1)%len(rings))*n
            for i in range(n):
                k = (i+1)%n
                self.f.append([a+i,a+k,b+k,b+i])
        if not closed:
            self.f.append(list(range(start+n-1,start-1,-1)))
            end = start+n*(len(rings)-1)
            self.f.append(list(range(end,end+n)))
        return self

    def profile(self,x,y,profile,*,stretch=0,sides=48,front=False,closed=False):
        rows=[]
        for r,z in profile:
            pts=[]
            for k in range(sides):
                a = tau*k/sides
                if stretch:
                    a -= pi/2
                dx = x + r*cos(a) + (stretch if k<=sides//2 else -stretch)
                dy = y + r*sin(a)
                pts.append([dx,-z,dy] if front else [dx,dy,z])
            rows.append(pts)
        return self.surface(rows,closed)

    def disc(self,x,y,z0,z1,r,bevel=.02,**kw):
        b=min((z1-z0)*.499,r*.49,bevel)
        def quarter(h,start):
            return [(r-b+b*cos(a),h+b*sin(a)) for a in (start+i*pi/8 for i in range(5))]
        prof = [(r-b-.001,z0)] + quarter(z0+b,-pi/2) + quarter(z1-b,0) + [(r-b-.001,z1)]
        return self.profile(x,y,prof,**kw)

    def torus(self,x,y,z,r,t,**kw):
        return self.profile(x,y,[(r+t*cos(a*tau/10),z+t*sin(a*tau/10)) for a in range(10)],closed=True,**kw)

    def arch(self,r,t,y,base=1.42):
        rows=[]
        for i in range(83):
            a=pi*min(80,max(i-1,0))/80
            z=base if i not in (0,82) else .46
            rows.append([[(r+t*cos(b))*cos(a),y+t*sin(b),z+(r+t*cos(b))*sin(a)] for b in [j*tau/12 for j in range(12)]])
        return self.surface(rows)

    def sphere(self,r):
        return self.profile(0,0,[(r*sin(a),-r*cos(a)) for a in (i*pi/40 for i in range(1,40))],sides=72)


def design():
    parts=[]
    def part(*args):
        m=Part(*args)
        parts.append(m)
        return m

    # Ovoid enamel chassis on recessed, knurled feet.
    part('Backdrop','Set').disc(0,0,-.4,0,80,sides=16)
    feet=part('Isolators','Midnight')
    for x in (-2.6,2.6):
        for y in (-.98,.98):
            feet.disc(x,y,0,.18,.255,.044,sides=24)
    for n,col,a,b,r,bevel in [('Keel','Midnight',.115,.31,1.76,.085),
                               ('Belt','Brass',.295,.35,1.767,.019),
                               ('Console','Verde',.345,.61,1.77,.07),
                               ('Inlay','Bone',.605,.665,1.685,.024)]:
        part(n,col).disc(0,0,a,b,r,bevel,stretch=2.68,sides=66)
    part('Rim','Brass').torus(0,0,.659,1.61,.016,stretch=2.68,sides=66)
    # Rear arch, twin brass rails and crown hardware.
    part('Halo-Outer','Brass').arch(3.53,.033,1.05)
    part('Halo-Inner','Brass').arch(3.12,.032,1.05)
    part('Halo-Lining','Midnight').arch(3.30,.175,1.245)
    for col,r,a,b in [('Midnight',.195,.65,.91),('Brass',.173,.90,.98),('Persimmon',.145,.97,1.13)]:
        mount=part('Sockets-'+col,col)
        for x in (-3.34,3.34):
            mount.disc(x,1.05,a,b,r,.015,sides=28)
    bolts=part('Index-Dots','Bone')
    for i in range(15):
        a=(i+.5)*pi/15
        bolts.disc(3.34*cos(a),1.42+3.34*sin(a),-.999,-.938,.054 if i%3==1 else .032,.01,front=True,sides=16)
    for n,col,rad,d in [('Outer','Midnight',.283,-.886),('Lip','Brass',.232,-.837),('Inner','Persimmon',.177,-.805)]:
        part('Crown-'+n,col).disc(0,4.76,-1.08,d,rad,.021,front=True)
    # Floating tone pads with brass inserts and patterned barrels.
    ballinfo = simulation()['bodies']
    for i,(x,y,h,frames,phase,col) in enumerate(STATIONS):
        label='Station-'+str(i+1)+'-'
        part('Orb-'+str(i+1),col,ballinfo[i]['position']).sphere(RADIUS)
        def pad(name,mat,r,a,b,bvl=.015):
            part(label+name,mat).disc(x,y,a,b,r,bvl,sides=56)
        pad('Collar','Brass',.719,.664,.717)
        pad('Plinth','Midnight',.686,.714,h-.139,.037)
        pad('Slats','Verde',.604,.739,h-.155)
        slots=part(label+'Flutes','Lagoon')
        for j in range(36):
            a=j*tau/36
            slots.disc(x+.687*cos(a),y+.687*sin(a),.743,h-.18,.026,.009,sides=8)
        pad('Lip','Brass',.696,h-.18,h-.129)
        pad('Edge','Bone',.708,h-.13,h-.044,.026)
        pad('Drum',col,.651,h-.045,h-.006,.018)
        part(label+'Bead','Brass').torus(x,y,h,.53,.008)
        pad('Membrane','Bone',.494,h-.012,h,.004)
        # Five enamel score lights per channel.
        socket=part(label+'Indicator-Bezels','Midnight')
        lens=part(label+'Lamps',col)
        for j in range(5):
            xx=x+(j-2)*.147
            socket.disc(xx,-1.114,.659,.703,.061,.011,sides=16)
            lens.disc(xx,-1.114,.70,.715,.042,.006,sides=16)
    for x in (-3.59,3.59):
        label='Left-' if x<0 else 'Right-'
        for n,c,z,r,h in [('Panel','Midnight',.66,.325,.052),('Dial','Brass',.71,.253,.185),('Label','Verde',.888,.22,.026)]:
            part(label+n,c).disc(x,-.2,z,z+h,r,.016,sides=40)
        part(label+'Spot','Bone').disc(x+.083,-.295,.909,.92,.034,.002,sides=16)
        dots=part(label+'Dots','Brass')
        for j in range(11):
            a=pi*(-.25+j*.15)
            dots.disc(x+.392*cos(a),-.2+.392*sin(a),.662,.681,.018,.004,sides=10)
    return parts


def steps():
    result=[]
    def add(op,**params):
        result.append(dict(operation=op,parameters=params))
    for n,(c,rough,m) in COLORS.items():
        add('material.create',name=n,color=c,metallic=m,roughness=rough,coat=.19 if n!='Set' else 0)
    for part in design():
        add('mesh.data',name=part.name,vertices=part.v,faces=part.f,location=part.loc or [0,0,0])
        add('api.call',name=part.name,operator='object.shade_smooth')
        add('material.assign',name=part.name,material=part.finish)
    add('animation.timeline',start=1,end=96,fps=24,frame=1)
    add('world.background',color=[.58,.72,.85],strength=.42)
    add('camera.create',name='Studio',location=[4.3,-18,10.3],target=[0,0,2.12],type='ORTHO',ortho_scale=11.1)
    for name,loc,col,energy,size in [
            ('Softbox',[-4,-4,9],'#FFE3C6',1060,5.5),
            ('Bounce',[6,-2,6],'#D7F0FF',455,4.0),
            ('Rimlight',[2,4,8],'#FFF5DF',1210,3.75)]:
        add('light.create',name=name,type='AREA',location=loc,target=[0,0,1.4],energy=energy,color=col,size=size)
    return result


