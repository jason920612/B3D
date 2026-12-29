// Settings and integration weights only. No expected values are uploaded.
StructuredBuffer<float4> parameters : register(t0);
StructuredBuffer<float2> lut : register(t1);
#include "optical_core.hlsl"

RWStructuredBuffer<float4> results : register(u0);
cbuffer Calibration : register(b0) { uint order; }
static const float PI=3.141592653589793;
groupshared float3 part0[64],part1[64],part2[64];

[numthreads(64,1,1)]
void main(uint lane:SV_GroupIndex,uint3 group:SV_GroupID) {
    uint i=group.x;
    float4 p=parameters[order+2*i], args=parameters[order+2*i+1];
    uint mode=(uint)p.x;
    float3 a=0,b=0,total=0;
    Surface s=(Surface)0;
    s.normalAlpha=s.geomF0=s.viewDir=float4(0,0,1,0);
    if (mode<=2) {
        // 0 point, 1 directional, 2 uniform radiance disk, oriented towards receiver.
        Light l=(Light)0;
        l.posKind.w=(mode==1) ? 0 : 1;
        l.axisOuter.z=-1;
        float d=p.y;
        float3 color=args.xyz;
        if (mode==2) {
            const uint rings=1024;
            for(uint j=lane;j<rings;j+=64) {
                float r=d*sqrt((j+.5)/rings);
                l.posKind.xyz=float3(r,0,d);
                float3 wi;
                float geometry=incident(s,l,wi);
                a+=color*(geometry*max(wi.z,0)*PI*d*d/rings);
            }
        } else if (lane==0) {
            l.posKind.xyz=d*float3(sin(p.z),0,cos(p.z));
            float3 wi;
            a=color*incident(s,l,wi);
        }
        b=a*(p.w/PI);
    } else if (mode==3 || mode==4) {
        // Uniform white environment. Integrate directions, independent of the CPU half-vector reference.
        s.normalAlpha.w=p.y;
        s.geomF0.w=.04;
        s.baseMetal=float4(args.xyz,p.w);
        s.viewDir.xyz=float3(sin(p.z),0,cos(p.z));
        [loop] for(uint k=lane;k<order*order;k+=64) {
            float2 u=parameters[k/order].xy, v=parameters[k%order].xy;
            float phi=PI*v.x, r=sqrt(1-u.x*u.x);
            float3 wi=float3(r*cos(phi),r*sin(phi),u.x);
            float weight=2*u.x*u.y*v.y;
            if(mode==3) {
                Lobes l=evalSurface(s,wi);
                total+=l.total*weight;
                a+=l.specular*weight;
                b+=l.diffuse*weight;
            } else {
                a+=args.xyz*weight;
            }
        }
    } else if (mode==5) {
        float3 ray=reflect(float3(-sin(p.z),0,-cos(p.z)),float3(0,0,1));
        if(lane==0)results[3*i]=float4(ray,ray.z>0 ? length(ray) : 0);
        return;
    } else {
        float from=p.y,to=p.w,ci=cos(p.z);
        float3 ray=refract(float3(sin(p.z),0,-ci),float3(0,0,1),from/to);
        bool tir=dot(ray,ray)==0;
        float ct=-ray.z;
        float2 si=float2(from,to)*ci, st=float2(to,from)*ct;
        float2 r=(si-st)/(si+st);
        float R=tir ? 1 : .5*dot(r,r);
        if(lane==0) {
            results[3*i]=float4(R,1-R,tir ? 1 : 0,ct);
            results[3*i+1]=float4(ray,0);
        }
        return;
    }
    part2[lane]=total;
    part0[lane]=a;
    part1[lane]=b;
    GroupMemoryBarrierWithGroupSync();
    [unroll] for (uint step=32;step>0;step>>=1) {
        if(lane<step) {
            part2[lane]+=part2[lane+step];
            part0[lane]+=part0[lane+step];
            part1[lane]+=part1[lane+step];
        }
        GroupMemoryBarrierWithGroupSync();
    }
    if(lane==0) {
        results[3*i+2]=float4(part2[0],0);
        results[3*i]=float4(part0[0],0);
        results[3*i+1]=float4(part1[0],0);
    }
}
