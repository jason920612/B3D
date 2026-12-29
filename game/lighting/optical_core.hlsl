struct Surface {
    float4 posWeight, normalAlpha, geomF0, baseMetal, viewDir;
    uint shadowOffset;
};
struct Light {
    float4 posKind, axisOuter, colorInner;
    int shadow;
};
float2 rowEnergy(uint row,float mu) {
    float x=sqrt(mu)*96;
    uint i=min(95u,(uint)x), k=row*97+i;
    return lerp(lut[k],lut[k+1],x-i);
}
float energy(float alpha,float mu,float f0) {
    float y=alpha*100;
    uint i=min(99u,(uint)y);
    float2 b=lerp(rowEnergy(i,mu),rowEnergy(i+1,mu),i ? y-i : (alpha-.002)/.008);
    return saturate(lerp(b.y,b.x,f0));
}
float smith(float a2,float u) {
    return 2/(u+sqrt(a2+(1-a2)*u*u));
}
float incident(Surface s, Light l, out float3 wi) {
    wi=0;
    bool sun=l.posKind.w==0;
    float3 d=l.posKind.xyz-s.posWeight.xyz;
    float r2=dot(d,d);
    if (!sun && r2==0) return asfloat(0x7fc00000u);
    wi=sun ? -l.axisOuter.xyz : d*rsqrt(r2);
    float3 n=s.normalAlpha.xyz, wo=s.viewDir.xyz;
    float nl=saturate(dot(n,wi)), nv=saturate(dot(n,wo));
    if (dot(wi,s.geomF0.xyz)<=0 || nl<=0 || nv<=0) return 0;
    float factor=sun ? nl : nl/r2;
    if (l.posKind.w==2) {
        float cosine=clamp(-dot(wi,l.axisOuter.xyz),-1,1);
        if (cosine<l.colorInner.w) {
            if (cosine<=l.axisOuter.w) return 0;
            float t=(cosine-l.axisOuter.w)/(l.colorInner.w-l.axisOuter.w);
            factor*=t*t*(3-2*t);
        }
    }
    return factor;
}

struct Lobes { float3 specular, diffuse, total; };
Lobes evalSurface(Surface s, float3 wi) {
    float3 n=s.normalAlpha.xyz, wo=s.viewDir.xyz;
    float nl=saturate(dot(n,wi)), nv=saturate(dot(n,wo));
    float3 h=normalize(wi+wo);
    float vh=saturate(dot(h,wo)), nh=saturate(dot(h,n));
    float a=s.normalAlpha.w, a2=a*a, f0=s.geomF0.w;
    float3 tangent=cross(n,h);
    float q=a/(dot(tangent,tangent)+a2*nh*nh);
    float spec=q*q*.25*smith(a2,nl)*smith(a2,nv);
    float x=1-vh, falloff=x*x*x*x*x;
    float diffuse=(1-energy(a,nl,f0))*(1-energy(a,nv,f0));
    Lobes lobes;
    lobes.diffuse=s.baseMetal.xyz*(diffuse*(1-s.baseMetal.w));
    lobes.specular=spec*lerp(lerp(f0,1,falloff),lerp(s.baseMetal.xyz,1,falloff),s.baseMetal.w);
    float3 dielectric=s.baseMetal.xyz*diffuse+spec*lerp(f0,1,falloff);
    float3 metal=spec*lerp(s.baseMetal.xyz,1,falloff);
    lobes.total=lerp(dielectric,metal,s.baseMetal.w);
    return lobes;
}
