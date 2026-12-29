cbuffer Constants : register(b0) {
    row_major float4x4 vp;
    float4 forward;
    float4 light;
    row_major float4x4 lampPosition;
    row_major float4x4 lampIntensity;
};
Texture2DArray<float4> albedo : register(t0);
SamplerState bilinear : register(s0);

struct Vertex {
    float3 position : POSITION;
    float3 normal : NORMAL;
    float2 uv : TEXCOORD;
    float4 m0 : MODEL0;
    float4 m1 : MODEL1;
    float4 m2 : MODEL2;
    float4 m3 : MODEL3;
    float4 n0 : INORMAL0;
    float4 n1 : INORMAL1;
    float4 n2 : INORMAL2;
    float4 color : COLOR;
    uint id : ID;
    uint layer : LAYER;
};

struct Surface {
    float4 clip : SV_Position;
    float3 relative : TEXCOORD0;
    float3 normal : TEXCOORD1;
    float2 uv : TEXCOORD2;
    nointerpolation float2 uvScale : TEXCOORD3;
    nointerpolation float4 color : COLOR;
    nointerpolation uint id : ID;
    nointerpolation uint layer : LAYER;
};

Surface VSMain(Vertex v) {
    Surface s;
    float4 p = mul(float4x4(v.m0, v.m1, v.m2, v.m3), float4(v.position, 1));
    s.clip = mul(vp, p);
    s.relative = p.xyz;
    s.normal = mul(float3x3(v.n0.xyz, v.n1.xyz, v.n2.xyz), v.normal);
    s.uv = v.uv;
    // M08 stores the occupied part of a repeat-padded texture layer here.
    s.uvScale = float2(v.n0.w, v.n1.w);
    s.color = v.color;
    s.id = v.id;
    s.layer = v.layer;
    return s;
}

struct Targets {
    float4 scene : SV_Target0;
    float depth : SV_Target1;
    float4 normal : SV_Target2;
    uint id : SV_Target3;
    float4 display : SV_Target4;
};

#ifdef B3D_PLAYER_SUN_DXR
RaytracingAccelerationStructure playerWorld : register(t1);

bool sunBlocked(float3 position, uint instanceId, uint primitiveId) {
    RayDesc ray;
    ray.Origin = position;
    ray.Direction = light.xyz;
    ray.TMin = 0;
    ray.TMax = asfloat(0x7f7fffffu);
    // 每個網格的 BLAS 只有一份幾何，圖元順序和 DrawIndexedInstanced 相同。
    // 僅略過發射射線的三角形，保留同一實例的其他遮擋面及緊貼表面的薄片。
    RayQuery<RAY_FLAG_FORCE_NON_OPAQUE | RAY_FLAG_SKIP_PROCEDURAL_PRIMITIVES |
             RAY_FLAG_ACCEPT_FIRST_HIT_AND_END_SEARCH> query;
    query.TraceRayInline(playerWorld, RAY_FLAG_NONE, 1, ray);
    while (query.Proceed()) {
        if (query.CandidateType() != CANDIDATE_NON_OPAQUE_TRIANGLE) continue;
        if (query.CandidateInstanceID() == instanceId &&
            query.CandidatePrimitiveIndex() == primitiveId) continue;
        query.CommitNonOpaqueTriangleHit();
    }
    return query.CommittedStatus() == COMMITTED_TRIANGLE_HIT;
}

Targets PSMain(Surface s, uint primitiveId : SV_PrimitiveID) {
#else
Targets PSMain(Surface s) {
#endif
    Targets t;
    float3 n = normalize(s.normal);
    float2 uv = s.uvScale.x > 0 ? frac(s.uv) * s.uvScale : s.uv;
    float3 base = s.color.rgb * albedo.SampleLevel(bilinear, float3(uv, s.layer), 0).rgb;
    float intensity = light.w == 0 ? 1 : 0.1 + 0.9 * max(dot(n, light.xyz), 0);
#ifdef B3D_PLAYER_SUN_DXR
    bool blocked = false;
    // 骨架預覽的 alpha=1 代表不透明，只有玩家顯示模式把它解讀為發光。
    bool emissive = light.w >= 2 && (s.color.a == 1 || s.color.a == 3);
    [branch] if (light.w != 0 && !emissive && dot(n, light.xyz) > 0)
        blocked = sunBlocked(s.relative, s.id, primitiveId);
    if (blocked) intensity = 0.1;
#endif
    t.scene = float4(base * intensity, 1);
    float3 extra = 0;
    if (light.w != 0 && lampPosition[0].w > 0) {
        [unroll] for (int i = 0; i < 4; ++i) {
            float3 d = lampPosition[i].xyz - s.relative;
            float r2 = dot(d, d);
            float cosI = saturate(dot(n, d) * rsqrt(max(r2, 1e-20)));
            extra += lampIntensity[i].xyz * (cosI / max(r2, 0.01));
        }
        // Unit-Y RGB candela -> lux -> Lambert radiance, fixed preview exposure -3 EV.
        extra *= base * (0.125 / 3.14159265359);
        t.scene.rgb += extra;
    }
    t.depth = dot(s.relative, forward.xyz);
    t.normal = float4(n, 1);
    t.id = s.id;
    float3 x = saturate(t.scene.rgb);
    t.display = float4(lerp(12.92 * x, 1.055 * pow(x, 1.0 / 2.4) - 0.055, step(0.0031308, x)), 1);
    // Player display pass. M7 capture (unlit / preview) retains the original planes.
    if (light.w >= 2) {
        bool rain = light.w == 3;
        bool glow = s.color.a == 1 || s.color.a == 3;
        float sun = saturate(dot(n, light.xyz));
        float shade = glow ? 1.13 : 0.77 + 0.16 * n.z + sun * (rain ? 0.19 : 0.4);
#ifdef B3D_PLAYER_SUN_DXR
        // 只移除日光直射項。天空補色仍由表面原本的方向決定。
        if (blocked) shade = 0.77 + 0.16 * n.z;
#endif
        float3 paint = 255 * pow(saturate(base), 1.0 / 2.2) * shade;
        if (!glow && any(extra > 0))
            paint = 255 * pow(saturate(base * pow(max(shade,0),2.2) + extra), 1.0 / 2.2);
        if (!glow) paint += float3(2, 6, 13) * (1 - sun);
        if (s.color.a == 2) {
            uint2 pixel = uint2(s.clip.xy);
            uint noise = ((pixel.x / 17u) * 196314165u + pixel.y * 2654435761u) >> 28;
            paint += float3(0.45, 0.78, 1) * (8 * sin(pixel.y * 1.713) + noise * 0.85);
        }
        uint packed = uint(forward.w);
        float3 haze = float3(packed >> 16, (packed >> 8) & 255, packed & 255);
        float fog = t.depth * (rain ? 0.012 : 0.0038);
        float amount = (glow ? 0.18 : 0.88) * fog / (1 + fog);
        // Alpha zero is sky. Mark visible lamp pixels for the CPU halo.
        t.display = float4(saturate(lerp(paint, haze, amount) / 255), s.color.a == 3 ? 0.5 : 1);
    }
    return t;
}
