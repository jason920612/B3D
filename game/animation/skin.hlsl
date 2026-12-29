// Row 0 stores the vertex count. Each vertex has three rows followed by
// variable-length morphs and influences. Bone poses are sampled on the authority.
StructuredBuffer<float4> source : register(t0);
RWByteAddressBuffer outputVertices : register(u0);

float3 rotateBy(float4 q, float3 p) {
    float3 c = cross(q.xyz, p);
    return p + 2 * (q.w * c + cross(q.xyz, c));
}

[numthreads(64,1,1)]
void CSMain(uint3 tid : SV_DispatchThreadID) {
    if (tid.x >= (uint)source[0].x) return;
    uint base = 1 + tid.x * 3;
    float4 pos = source[base];
    float4 normal = source[base + 1];
    uint3 span = (uint3)source[base + 2].xyz;
    uint k = span.x;
    for (uint i = 0; i < span.y; ++i) {
        float4 delta = source[k++];
        pos.xyz += delta.xyz * delta.w;
    }
    float3 deformed = 0;
    float3 n = 0;
    for (uint i = 0; i < span.z; ++i) {
        float4 v = float4(pos.xyz, 1);
        float3 bind = float3(dot(v, source[k]), dot(v, source[k+1]), dot(v, source[k+2]));
        float3 a = source[k].xyz, b = source[k+1].xyz, c = source[k+2].xyz;
        float3 cofactor = cross(b,c);
        float3 bnormal = mul(float3x3(cofactor, cross(c,a), cross(a,b)), normal.xyz) / dot(a,cofactor);
        float4 q = source[k+3];
        float4 shift = source[k+4];
        deformed += (rotateBy(q, bind) + shift.xyz) * shift.w;
        n += rotateBy(q, bnormal) * shift.w;
        k += 5;
    }
    uint offset = tid.x * 32;
    outputVertices.Store3(offset, asuint(deformed));
    outputVertices.Store3(offset + 12, asuint(dot(n,n) > 1e-12 ? normalize(n) : normal.xyz));
    outputVertices.Store2(offset + 24, asuint(float2(pos.w, normal.w)));
}
