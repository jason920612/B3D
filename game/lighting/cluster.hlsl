struct Surface {
    float4 posWeight, normalAlpha, geomF0, baseMetal, viewDir;
    uint shadowOffset;
};
struct Light {
    float4 posKind, axisOuter, colorInner;
    int shadow;
};
StructuredBuffer<Surface> surfaces : register(t0);
StructuredBuffer<Light> lights : register(t1);
StructuredBuffer<float> visibility : register(t2);
StructuredBuffer<uint2> clusters : register(t3);
StructuredBuffer<float2> lut : register(t4);
RWStructuredBuffer<float4> outputRGB : register(u0);
cbuffer Settings : register(b0) { uint lightCount; }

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
float3 shade(Surface s, Light l) {
    bool sun=l.posKind.w==0;
    float3 d=l.posKind.xyz-s.posWeight.xyz;
    float r2=dot(d,d);
    if (!sun && r2==0) return asfloat(0x7fc00000u).xxx;
    float3 wi=sun ? -l.axisOuter.xyz : d*rsqrt(r2);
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
    if (l.shadow>=0) factor*=visibility[s.shadowOffset+l.shadow];
    float3 h=normalize(wi+wo);
    float vh=saturate(dot(h,wo)), nh=saturate(dot(h,n));
    float a=s.normalAlpha.w, a2=a*a, f0=s.geomF0.w;
    float3 tangent=cross(n,h);
    float q=a/(dot(tangent,tangent)+a2*nh*nh);
    float spec=q*q*.25*smith(a2,nl)*smith(a2,nv);
    float x=1-vh, falloff=x*x*x*x*x;
    float diffuse=(1-energy(a,nl,f0))*(1-energy(a,nv,f0));
    float3 dielectric=s.baseMetal.xyz*diffuse+spec*lerp(f0,1,falloff);
    float3 metal=spec*lerp(s.baseMetal.xyz,1,falloff);
    return l.colorInner.xyz*(factor/3.141592653589793)*lerp(dielectric,metal,s.baseMetal.w);
}

groupshared float3 lo[64], hi[64];
groupshared uint keep[32];
groupshared uint indices[32], count;

[numthreads(64,1,1)]
void main(uint lane:SV_GroupIndex,uint3 group:SV_GroupID) {
    uint2 range=clusters[group.x];
    uint index=range.x+min(lane,range.y-1);
    Surface s=surfaces[index];
    lo[lane]=hi[lane]=s.posWeight.xyz;
    GroupMemoryBarrierWithGroupSync();
    [unroll] for (uint step=32;step>0;step>>=1) {
        if (lane<step) {
            lo[lane]=min(lo[lane],lo[lane+step]);
            hi[lane]=max(hi[lane],hi[lane+step]);
        }
        GroupMemoryBarrierWithGroupSync();
    }
    float3 center=(lo[0]+hi[0])*.5;
    float radius=length(hi[0]-lo[0])*.5;
    float3 rgb=0;
    uint retained=0;
    [loop] for (uint first=0;first<lightCount;first+=32) {
        if (lane<32 && first+lane<lightCount) {
            Light l=lights[first+lane];
            float3 c=center-l.posKind.xyz;
            float distance=length(c), cosine=l.axisOuter.w;
            float bound=cosine*(cosine>=0 ? max(0,distance-radius) : distance+radius);
            float eps=2e-6*(1+length(center)+length(l.posKind.xyz)+radius);
            // Only reject a spot if the entire bounding sphere misses its cone.
            keep[lane]=(l.posKind.w!=2 || dot(c,l.axisOuter.xyz)+radius+eps>=bound);
        }
        GroupMemoryBarrierWithGroupSync();
        if (lane==0) {
            count=0;
            for (uint j=0;j<min(32u,lightCount-first);++j)
                if (keep[j]) indices[count++]=first+j;
        }
        GroupMemoryBarrierWithGroupSync();
        retained+=count;
        if (lane<range.y)
            for (uint k=0;k<count;++k) rgb+=shade(s,lights[indices[k]]);
        GroupMemoryBarrierWithGroupSync();
    }
    if (lane<range.y) outputRGB[index]=float4(rgb*s.posWeight.w,retained);
}
