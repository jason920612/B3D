#pragma once
#include "vk_resources.hpp"

namespace b3d::render::vk {
struct Shader {
    VkDevice device;
    VkShaderModule handle{};
    Shader(VkDevice dev, const Path& path) : device(dev) {
        auto binary = read_file(path);
        if (binary.size() < 20 || binary.size() % 4)
            throw Error("INVALID_ARGUMENT", "Malformed SPIR-V module");
        std::vector<uint32_t> words(binary.size()/4);
        std::memcpy(words.data(), binary.data(), binary.size());
        VkShaderModuleCreateInfo ci{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO};
        ci.codeSize = binary.size();
        ci.pCode = words.data();
        check(vkCreateShaderModule(device, &ci, nullptr, &handle), "vkCreateShaderModule");
    }
    ~Shader() { vkDestroyShaderModule(device, handle, nullptr); }
};

struct Pipeline {
    VkDevice dev{};
    VkPipeline handle{};
    VkPipelineLayout layout{};
    VkDescriptorSetLayout setLayout{};
    VkDescriptorPool pool{};
    VkDescriptorSet set{};
    VkSampler sampler{};

    ~Pipeline() {
        if (!dev) return;
        vkDestroyPipeline(dev, handle, nullptr);
        vkDestroyPipelineLayout(dev, layout, nullptr);
        vkDestroyDescriptorPool(dev, pool, nullptr);
        vkDestroyDescriptorSetLayout(dev, setLayout, nullptr);
        vkDestroySampler(dev, sampler, nullptr);
    }
    void init(VkDevice device, const Path& path) {
        dev = device;
        VkSamplerCreateInfo sc{VK_STRUCTURE_TYPE_SAMPLER_CREATE_INFO};
        sc.magFilter = sc.minFilter = VK_FILTER_LINEAR;
        sc.addressModeU = sc.addressModeV = sc.addressModeW = VK_SAMPLER_ADDRESS_MODE_REPEAT;
        sc.maxLod = 0;
        check(vkCreateSampler(dev, &sc, nullptr, &sampler), "vkCreateSampler");

        VkDescriptorSetLayoutBinding bindings[] = {
            {0,VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER,1,VK_SHADER_STAGE_VERTEX_BIT|VK_SHADER_STAGE_FRAGMENT_BIT,nullptr},
            {1,VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE,1,VK_SHADER_STAGE_FRAGMENT_BIT,nullptr},
            {2,VK_DESCRIPTOR_TYPE_SAMPLER,1,VK_SHADER_STAGE_FRAGMENT_BIT,&sampler}};
        VkDescriptorSetLayoutCreateInfo dc{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO};
        dc.bindingCount = 3;
        dc.pBindings = bindings;
        check(vkCreateDescriptorSetLayout(dev, &dc, nullptr, &setLayout), "vkCreateDescriptorSetLayout");
        VkDescriptorPoolSize sizes[] = {{VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER,1},
            {VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE,1}, {VK_DESCRIPTOR_TYPE_SAMPLER,1}};
        VkDescriptorPoolCreateInfo pc{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO};
        pc.maxSets = 1;
        pc.poolSizeCount = 3;
        pc.pPoolSizes = sizes;
        check(vkCreateDescriptorPool(dev, &pc, nullptr, &pool), "vkCreateDescriptorPool");
        VkDescriptorSetAllocateInfo alloc{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO};
        alloc.descriptorPool = pool;
        alloc.descriptorSetCount = 1;
        alloc.pSetLayouts = &setLayout;
        check(vkAllocateDescriptorSets(dev, &alloc, &set), "vkAllocateDescriptorSets");
        VkPipelineLayoutCreateInfo lc{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO};
        lc.setLayoutCount = 1;
        lc.pSetLayouts = &setLayout;
        check(vkCreatePipelineLayout(dev, &lc, nullptr, &layout), "vkCreatePipelineLayout");

        Shader vs(dev, path / "vs.spv"), ps(dev, path / "ps.spv");
        VkPipelineShaderStageCreateInfo stages[] = {
            {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,nullptr,0,VK_SHADER_STAGE_VERTEX_BIT,vs.handle,"VSMain"},
            {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO,nullptr,0,VK_SHADER_STAGE_FRAGMENT_BIT,ps.handle,"PSMain"}};
        VkVertexInputBindingDescription slots[] = {
            {0,sizeof(Vertex),VK_VERTEX_INPUT_RATE_VERTEX},{1,sizeof(Instance),VK_VERTEX_INPUT_RATE_INSTANCE}};
        static_assert(sizeof(Vertex)==32 && sizeof(Instance)==160 && offsetof(Instance,id)==144);
        VkVertexInputAttributeDescription attributes[13] = {
            {0,0,VK_FORMAT_R32G32B32_SFLOAT,0}, {1,0,VK_FORMAT_R32G32B32_SFLOAT,12},
            {2,0,VK_FORMAT_R32G32_SFLOAT,24}};
        for (uint32_t i=0; i<7; ++i) attributes[3+i] = {3+i,1,VK_FORMAT_R32G32B32A32_SFLOAT,i*16};
        attributes[10] = {10,1,VK_FORMAT_R32G32B32A32_SFLOAT,128};
        attributes[11] = {11,1,VK_FORMAT_R32_UINT,144};
        attributes[12] = {12,1,VK_FORMAT_R32_UINT,148};
        VkPipelineVertexInputStateCreateInfo vi{VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO};
        vi.vertexBindingDescriptionCount = 2;
        vi.pVertexBindingDescriptions = slots;
        vi.vertexAttributeDescriptionCount = 13;
        vi.pVertexAttributeDescriptions = attributes;
        VkPipelineInputAssemblyStateCreateInfo ia{VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO};
        ia.topology = VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST;
        VkPipelineViewportStateCreateInfo vp{VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO};
        vp.viewportCount = vp.scissorCount = 1;
        VkDynamicState dynamic[] = {VK_DYNAMIC_STATE_VIEWPORT, VK_DYNAMIC_STATE_SCISSOR};
        VkPipelineDynamicStateCreateInfo dyn{VK_STRUCTURE_TYPE_PIPELINE_DYNAMIC_STATE_CREATE_INFO};
        dyn.dynamicStateCount = 2;
        dyn.pDynamicStates = dynamic;
        VkPipelineRasterizationStateCreateInfo rs{VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO};
        rs.frontFace = VK_FRONT_FACE_COUNTER_CLOCKWISE;
        rs.cullMode = VK_CULL_MODE_BACK_BIT;
        rs.lineWidth = 1;
        VkPipelineMultisampleStateCreateInfo ms{VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO};
        ms.rasterizationSamples = VK_SAMPLE_COUNT_1_BIT;
        VkPipelineDepthStencilStateCreateInfo ds{VK_STRUCTURE_TYPE_PIPELINE_DEPTH_STENCIL_STATE_CREATE_INFO};
        ds.depthTestEnable = ds.depthWriteEnable = VK_TRUE;
        ds.depthCompareOp = VK_COMPARE_OP_GREATER_OR_EQUAL;
        VkPipelineColorBlendAttachmentState targets[5]{};
        for (auto& target : targets) target.colorWriteMask = 15;
        VkPipelineColorBlendStateCreateInfo blend{VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO};
        blend.attachmentCount = 5;
        blend.pAttachments = targets;
        VkPipelineRenderingCreateInfo render{VK_STRUCTURE_TYPE_PIPELINE_RENDERING_CREATE_INFO};
        render.colorAttachmentCount = 5;
        render.pColorAttachmentFormats = targetFormats;
        render.depthAttachmentFormat = VK_FORMAT_D32_SFLOAT;
        VkGraphicsPipelineCreateInfo ci{VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO};
        ci.pNext = &render;
        ci.stageCount = 2;
        ci.pStages = stages;
        ci.pVertexInputState = &vi;
        ci.pInputAssemblyState = &ia;
        ci.pViewportState = &vp;
        ci.pRasterizationState = &rs;
        ci.pMultisampleState = &ms;
        ci.pDepthStencilState = &ds;
        ci.pColorBlendState = &blend;
        ci.pDynamicState = &dyn;
        ci.layout = layout;
        check(vkCreateGraphicsPipelines(dev, nullptr, 1, &ci, nullptr, &handle), "vkCreateGraphicsPipelines");
    }

    void update(VkBuffer constants, VkImageView texture) {
        VkDescriptorBufferInfo cb{constants,0,sizeof(Constants)};
        VkDescriptorImageInfo tex{nullptr,texture,VK_IMAGE_LAYOUT_SHADER_READ_ONLY_OPTIMAL};
        VkWriteDescriptorSet writes[] = {
            {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET,nullptr,set,0,0,1,VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER,nullptr,&cb},
            {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET,nullptr,set,1,0,1,VK_DESCRIPTOR_TYPE_SAMPLED_IMAGE,&tex}};
        vkUpdateDescriptorSets(dev, 2, writes, 0, nullptr);
    }
};
}

