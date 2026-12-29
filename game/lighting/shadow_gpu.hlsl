struct Page {
    float4 eyeSize, axisExtent, rightSplit, upFade;
    uint offset;
};
StructuredBuffer<Page> pages : register(t0);
StructuredBuffer<float> atlas : register(t1);
RWStructuredBuffer<float4> readback : register(u0);
cbuffer Settings : register(b0) {
    uint sampleCount;
    float distanceM;
    float texelM;
    uint guardWidth;
}

// Directional hard shadows for the ground receiver (+Z), with the production depth bias.
float probe(Page page, float3 p) {
    float3 d = p - page.eyeSize.xyz;
    uint size = (uint)page.eyeSize.w;
    float2 local = float2(dot(page.rightSplit.xyz,d),dot(page.upFade.xyz,d));
    float2 uv = (local/page.axisExtent.w + 1) * (size * .5);
    if (any(uv < 0) || any(uv > size)) return 1;
    uint2 texel = min((uint2)uv,size-1) + guardWidth;
    uint address = page.offset + texel.y*(size + 2*guardWidth) + texel.x;
    float z = dot(page.axisExtent.xyz,d);
    float c = clamp(abs(page.axisExtent.z),.001,1);
    float slope = sqrt(1-c*c)/c;
    float pitch = 2*page.axisExtent.w/size;
    float bias = min(.05,max(1,abs(z))*2.38418579e-7 + pitch*min(2,.71*slope + .02));
    return z - bias <= atlas[address] ? 1 : 0;
}

[numthreads(64,1,1)]
void main(uint3 tid : SV_DispatchThreadID) {
    uint i=tid.x;
    if (i>=sampleCount) return;
    float2 xy;
    if(i<65536) xy=(float2(i%256,i/256)+.5)/64-2;
    else if(i<65569) xy=float2(.25+texelM*(i-65536)/8,-1);
    else xy=float2(i==65569 ? -1 : 1,-1);
    uint k=0;
    [unroll] for(uint n=0;n<3;n++) k += (distanceM>pages[n].rightSplit.w) ? 1 : 0;
    Page activePage=pages[k];
    float visibility=probe(activePage,float3(xy,0));
    float mixWeight=0;
    if(k<3 && distanceM>activePage.rightSplit.w-activePage.upFade.w) {
        mixWeight=saturate(1-(activePage.rightSplit.w-distanceM)/activePage.upFade.w);
        visibility=lerp(visibility,probe(pages[k+1],float3(xy,0)),mixWeight);
    }
    readback[i]=float4(visibility,k,mixWeight,1);
}
