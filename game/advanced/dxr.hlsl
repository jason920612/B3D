// 一條射線獨佔一段輸出，首筆只存候選總數。即使寫滿亦跑完整遍歷。
struct ProbeRay {
    float3 origin;
    float start;
    float3 direction;
    float end;
};
struct Candidate {
    uint group;
    uint primitive;
    uint front;
    float t;
    float2 uv;
};
RaytracingAccelerationStructure world : register(t0);
StructuredBuffer<ProbeRay> rays : register(t1);
RWStructuredBuffer<Candidate> hits : register(u0);
cbuffer Settings : register(b0) { uint rayCount; uint capacity; }

[numthreads(64,1,1)]
void main(uint3 id : SV_DispatchThreadID) {
    if (id.x >= rayCount) return;
    ProbeRay r = rays[id.x];
    RayDesc segment;
    segment.Origin = r.origin;
    segment.Direction = r.direction;
    segment.TMin = r.start;
    segment.TMax = r.end;
    uint base = id.x * (capacity + 1);
    uint total = 0;
    // 不提交最近命中，保留同距介面、透明孔洞與後方表面。
    RayQuery<RAY_FLAG_FORCE_NON_OPAQUE | RAY_FLAG_SKIP_PROCEDURAL_PRIMITIVES> query;
    query.TraceRayInline(world, RAY_FLAG_NONE, 0xff, segment);
    while (query.Proceed()) {
        if (query.CandidateType() != CANDIDATE_NON_OPAQUE_TRIANGLE) continue;
        if (total < capacity) {
            Candidate c;
            c.group = query.CandidateInstanceID();
            c.primitive = query.CandidatePrimitiveIndex();
            c.front = query.CandidateTriangleFrontFace() ? 1 : 0;
            c.t = query.CandidateTriangleRayT();
            c.uv = query.CandidateTriangleBarycentrics();
            hits[base + 1 + total] = c;
        }
        ++total;
    }
    hits[base].group = total;
}
