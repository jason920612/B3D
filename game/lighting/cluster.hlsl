StructuredBuffer<float2> lut : register(t4);
#include "optical_core.hlsl"
StructuredBuffer<Surface> surfaces : register(t0);
StructuredBuffer<Light> lights : register(t1);
StructuredBuffer<float> visibility : register(t2);
StructuredBuffer<uint2> clusters : register(t3);
RWStructuredBuffer<float4> outputRGB : register(u0);
cbuffer Settings : register(b0) { uint lightCount; }

float3 shade(Surface s, Light l) {
    float3 wi;
    float factor=incident(s,l,wi);
    if (factor==0) return 0;
    if (l.shadow>=0) factor*=visibility[s.shadowOffset+l.shadow];
    Lobes result=evalSurface(s,wi);
    return l.colorInner.xyz*(factor/3.141592653589793)*result.total;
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
