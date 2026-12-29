"""Tk 靜態網格預覽。與原生播放器分離，無 GPU 或圖像套件相依。"""
from itertools import islice
from math import floor, hypot, sqrt

# 水平旋轉 30°，鏡頭向下 24°。右、上、相機方向為正交基。
C, S = sqrt(.75), .5
A, B = .40673664, .91354546
BASIS = {
    "斜視": ((C,S,0), (-S*A,C*A,B), (S*B,-C*B,A)),
    "俯視": ((1,0,0), (0,1,0), (0,0,1)),
    "正視": ((1,0,0), (0,0,1), (0,-1,0))
}


def dot(v, w):
    return v[0]*w[0]+v[1]*w[1]+v[2]*w[2]


def transform(m, p):
    x,y,z = p
    return tuple(m[i]*x+m[i+1]*y+m[i+2]*z+m[i+3] for i in (0,4,8))


def rgb(base, a, b, c, eye, chosen):
    x,y,z = b[0]-a[0], b[1]-a[1], b[2]-a[2]
    u,v,w = c[0]-a[0], c[1]-a[1], c[2]-a[2]
    n = (y*w-z*v,z*u-x*w,x*v-y*u)
    length = hypot(*n) or 1.
    light = dot(n, (-.57,-.55,.61))/length
    if dot(n,eye)<0:
        light = -light
    brightness = .42+.74*max(0.,light)
    def channel(x):
        x = max(0.,min(1.,x*brightness))
        return round(255*(12.92*x if x<.0031308 else 1.055*x**(1/2.4)-.055))
    channels = [channel(x) for x in base[:3]]
    if chosen:
        channels = [round(.70*x+.30*t) for x,t in zip(channels,(255,200,109))]
    return "#%02x%02x%02x" % tuple(channels)


def clip(points, left, right):
    # 分割視口的局部裁剪，避免放大之後的三角形越界。
    for edge,sign in ((left,1), (right,-1)):
        prev = points[-1]
        output = []
        for p in points:
            inside = sign*(p[0]-edge)>=0
            if inside != (sign*(prev[0]-edge)>=0):
                t = (edge-prev[0])/(p[0]-prev[0])
                output.append((edge,prev[1]+t*(p[1]-prev[1])))
            if inside:
                output.append(p)
            prev = p
        if len(output)<3:
            return []
        points = output
    return points


class MeshPreview:
    def scene_ids(self):
        return dict.fromkeys([*sorted(self.marked), *islice(self.rows,512)])

    def models(self):
        budget = 6000
        for rid in self.scene_ids():
            row = self.rows[rid]
            geom = row.get("geometry")
            if not geom or not row.get("visible", True):
                continue
            count = len(geom.get("indices",()))//3
            if not count or count>budget or len(geom.get("positions",()))>24000:
                continue
            try:
                matrix = self.matrix(rid)
            except ValueError:
                continue
            budget -= count
            yield rid, row, geom, [transform(matrix,v) for v in geom["positions"]]

    def angle_for(self, view):
        if not self.has_mesh:
            return "正視" if view else "俯視"
        return ("正視" if self.angle.get()!="正視" else "俯視") if view else self.angle.get()

    def project(self, p, view):
        right, up, eye = BASIS[self.angle_for(view)]
        diff = (p[0]-self.pan[0], p[1]-self.pan[1], p[2]-self.pan[2])
        return ((view+.5)*self.w/self.views+dot(diff,right)*self.scale,
                (self.h+24)*.5-dot(diff,up)*self.scale, dot(diff,eye))

    def delta(self, dx, dy, view):
        if self.angle_for(view)=="正視":
            return (dx,0,dy)
        if self.angle_for(view)=="斜視":
            return (C*dx-S*dy/A, S*dx+C*dy/A, 0)
        return (dx,dy,0)

    def frame_mesh(self, single=False):
        self.auto_fit = not single
        self.fit_single = single
        self.fit_size = None
        self.draw()

    def fit_mesh(self):
        if not self.has_mesh or self.w<60 or self.h<60:
            return
        size = (self.w,self.h,self.views,self.angle.get())
        if self.fit_size==size or (not self.auto_fit and not self.fit_single):
            return
        points = [v for rid,row,geom,verts in self.models() if not self.fit_single or rid in self.marked
                  for v in verts]
        if not points:
            return
        self.pan = [(min(axis)+max(axis))/2 for axis in zip(*points)]
        scale = 800.
        for view in range(self.views):
            r,u,_ = BASIS[self.angle_for(view)]
            if self.views == 1:
                for direction in (r,u):
                    projected = [dot(p,direction) for p in points]
                    correction = (min(projected)+max(projected))*.5-dot(self.pan,direction)
                    self.pan = [x+correction*d for x,d in zip(self.pan,direction)]
            span = [max(abs(dot(v,d)-dot(self.pan,d)) for v in points) for d in (r,u)]
            scale = min(scale,.44*self.w/self.views/max(.001,span[0]), .44*(self.h-24)/max(.001,span[1]))
        self.scale = max(.000001, scale)
        self.fit_size = size
        self.fit_single = False

    def slanted_grid(self, view, left, right, step):
        """地面網格的軸線應與物件移動方向一致。"""
        ox,oy = self.project((0,0,0),view)[:2]
        step *= self.scale
        for a, b, color in ((S/C*A, A/C, "#704043"),(-C/S*A,A/S,"#375950")):
            y0 = oy+a*(left-ox)
            y1 = oy+a*(right-ox)
            first = floor(-max(y0,y1)/(b*step))
            last = floor((self.h-min(y0,y1))/(b*step))
            for n in range(first,last+1):
                offset = n*b*step
                self.canvas.create_line(left,y0+offset,right,y1+offset,fill="#222b37" if n else color)

    def draw_mesh(self, view, left, right):
        c = self.canvas
        covered, faces = set(), []
        eye = BASIS[self.angle_for(view)][2]
        for rid, row, geom, verts in self.models():
            covered.add(rid)
            coords = [self.project(v,view) for v in verts]
            mats = row.get("materials") or []
            table = row.get("material_table") or {}
            slots = geom.get("slots") or []
            idx = geom["indices"]
            bottom = min(v[2] for v in verts)
            if not view:
                x,y = [(min(axis)+max(axis))/2 for axis in list(zip(*coords))[:2]]
                if left<x<right and 24<y<self.h:
                    self.centers[rid] = (round(x),round(y))
            for i in range(0,len(idx),3):
                a,b,d = idx[i:i+3]
                p,q,r = coords[a],coords[b],coords[d]
                cross = (p[0]-q[0])*(r[1]-q[1])-(p[1]-q[1])*(r[0]-q[0])
                if abs(cross)<.1 or max(p[1],q[1],r[1])<24 or min(p[1],q[1],r[1])>self.h:
                    continue
                poly = clip([p[:2],q[:2],r[:2]],left,right)
                if not poly:
                    continue
                slot = slots[i//3] if i//3<len(slots) else 0
                mat = table.get(mats[slot],{}) if 0<=slot<len(mats) else {}
                base = row.get("base_color") or mat.get("base_color") or [.35,.48,.57]
                color = rgb(base,verts[a],verts[b],verts[d],eye,rid in self.marked)
                depth = (p[2]+q[2]+r[2])/3
                faces.append(((bottom,depth),rid,poly,color))
        for order,rid,poly,color in sorted(faces,key=lambda f:f[0]):
            uid = c.create_polygon(*poly,fill=color,outline=color,width=1,tags="mesh")
            self.hits[uid] = rid,view,self.frame
        if not view:
            for rid in self.marked:
                if rid in self.centers and rid in covered:
                    x,y = self.centers[rid]
                    c.create_oval(x-5,y-5,x+5,y+5,outline="#ffc86d",width=2)
                    sign = -1 if x+120>right else 1
                    top = y+17 if y<66 else y-17
                    end = x+25*sign
                    c.create_line(x+5*sign,y,end,top,fill="#ffc86d",width=2)
                    label = c.create_text(end+6*sign,top,
                                          text=str(self.rows[rid].get("name") or rid)[:18],
                                          anchor="w" if sign>0 else "e",fill="#ffc86d")
                    x0,y0,x1,y1 = c.bbox(label)
                    c.create_rectangle(x0-5,y0-3,x1+5,y1+3,fill="#19212b",outline="#ffc86d")
                    c.tag_raise(label)
        return covered
