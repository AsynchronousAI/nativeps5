// Vulkan check of the picked occlusion accumulation (athei/mesa deb84a541 on the KosmicKrisp patch series, opt-in
// NPS5_KK_OCCLUSION_ACCUMULATE=1): one precise occlusion query spans two tessellated draws of 16 instanced rects in one render pass.
// KosmicKrisp runs the tessellation vertex/control stages as compute, so each draw starts a new Metal render encoder; with Metal's
// default visibility type every encoder restarts the count and the query reports one draw's samples. Expected: 2 x 16 x 256 = 8192,
// twice (the second round reuses the slot after vkCmdResetQueryPool). Shaders: ../tess (rect list as Kyty draws it).
// usage: run.sh (builds the shaders and this file)   exit 0 = both rounds match
#include <vulkan/vulkan.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#define CK(x) do { VkResult r_ = (x); if (r_ != VK_SUCCESS) { printf("FAIL %s = %d (line %d)\n", #x, r_, __LINE__); exit(2); } } while (0)
#define W 128
static VkDevice dev; static VkPhysicalDevice pd; static VkPhysicalDeviceMemoryProperties mp;
static uint32_t memtype(uint32_t bits, VkMemoryPropertyFlags f) {
  for (uint32_t i = 0; i < mp.memoryTypeCount; i++) if ((bits & (1u << i)) && (mp.memoryTypes[i].propertyFlags & f) == f) return i;
  printf("no memtype\n"); exit(2);
}
typedef struct { VkBuffer b; VkDeviceMemory m; void *p; } Buf;
static Buf mkbuf(VkDeviceSize sz, VkBufferUsageFlags u) {
  Buf r; VkBufferCreateInfo bi = {VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO, 0, 0, sz, u, VK_SHARING_MODE_EXCLUSIVE};
  CK(vkCreateBuffer(dev, &bi, 0, &r.b)); VkMemoryRequirements mr; vkGetBufferMemoryRequirements(dev, r.b, &mr);
  VkMemoryAllocateInfo ai = {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, 0, mr.size, memtype(mr.memoryTypeBits, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT)};
  CK(vkAllocateMemory(dev, &ai, 0, &r.m)); CK(vkBindBufferMemory(dev, r.b, r.m, 0)); CK(vkMapMemory(dev, r.m, 0, sz, 0, &r.p)); return r;
}
static VkShaderModule load(const char *path) {
  FILE *f = fopen(path, "rb"); if (!f) { printf("no %s\n", path); exit(2); }
  static uint32_t w[1 << 16]; size_t n = fread(w, 1, sizeof w, f); fclose(f);
  VkShaderModuleCreateInfo ci = {VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO, 0, 0, n, w}; VkShaderModule m; CK(vkCreateShaderModule(dev, &ci, 0, &m)); return m;
}
int main(int argc, char **argv) {
  (void)argc; (void)argv;
  VkApplicationInfo app = {VK_STRUCTURE_TYPE_APPLICATION_INFO, 0, "vkocclusion", 1, 0, 0, VK_API_VERSION_1_3};
  const char *iext[] = {"VK_KHR_portability_enumeration"};
  VkInstanceCreateInfo ici = {VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO, 0, VK_INSTANCE_CREATE_ENUMERATE_PORTABILITY_BIT_KHR, &app, 0, 0, 1, iext};
  VkInstance inst; if (vkCreateInstance(&ici, 0, &inst) != VK_SUCCESS) { ici.flags = 0; ici.enabledExtensionCount = 0; CK(vkCreateInstance(&ici, 0, &inst)); }
  uint32_t n = 1; vkEnumeratePhysicalDevices(inst, &n, &pd); if (!n) { printf("no device\n"); return 2; }
  VkPhysicalDeviceProperties pp; vkGetPhysicalDeviceProperties(pd, &pp); printf("device: %s\n", pp.deviceName);
  vkGetPhysicalDeviceMemoryProperties(pd, &mp);
  float prio = 1; VkDeviceQueueCreateInfo qi = {VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO, 0, 0, 0, 1, &prio};
  VkPhysicalDeviceVulkan13Features f13 = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_3_FEATURES}; f13.dynamicRendering = 1;
  VkPhysicalDeviceFeatures2 f2 = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2, &f13}; f2.features.tessellationShader = 1; f2.features.occlusionQueryPrecise = 1;
  VkDeviceCreateInfo dci = {VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO, &f2, 0, 1, &qi};
  CK(vkCreateDevice(pd, &dci, 0, &dev)); VkQueue q; vkGetDeviceQueue(dev, 0, 0, &q);
  // target
  VkImageCreateInfo ii = {VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO, 0, 0, VK_IMAGE_TYPE_2D, VK_FORMAT_R8G8B8A8_UNORM, {W, W, 1}, 1, 1, VK_SAMPLE_COUNT_1_BIT,
                          VK_IMAGE_TILING_OPTIMAL, VK_IMAGE_USAGE_COLOR_ATTACHMENT_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT};
  VkImage img; CK(vkCreateImage(dev, &ii, 0, &img)); VkMemoryRequirements mr; vkGetImageMemoryRequirements(dev, img, &mr);
  VkMemoryAllocateInfo ai = {VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, 0, mr.size, memtype(mr.memoryTypeBits, VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT)};
  VkDeviceMemory im; CK(vkAllocateMemory(dev, &ai, 0, &im)); CK(vkBindImageMemory(dev, img, im, 0));
  VkImageViewCreateInfo vi = {VK_STRUCTURE_TYPE_IMAGE_VIEW_CREATE_INFO, 0, 0, img, VK_IMAGE_VIEW_TYPE_2D, VK_FORMAT_R8G8B8A8_UNORM, {0}, {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1}};
  VkImageView view; CK(vkCreateImageView(dev, &vi, 0, &view));
  // geometry: a 4-vertex quad and 4 indices; a rect list uses the first 3
  Buf vb = mkbuf(64, VK_BUFFER_USAGE_VERTEX_BUFFER_BIT); float verts[8] = {-0.5f, -0.5f, 0.5f, -0.5f, -0.5f, 0.5f, 0.5f, 0.5f}; memcpy(vb.p, verts, sizeof verts);
  Buf ib = mkbuf(64, VK_BUFFER_USAGE_INDEX_BUFFER_BIT); uint16_t idx[4] = {0, 1, 2, 3}; memcpy(ib.p, idx, sizeof idx);
  // pipeline
  VkPipelineShaderStageCreateInfo st[4] = {
    {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, 0, 0, VK_SHADER_STAGE_VERTEX_BIT, load("rt.vert.spv"), "main"},
    {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, 0, 0, VK_SHADER_STAGE_TESSELLATION_CONTROL_BIT, load("rt.tesc.spv"), "main"},
    {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, 0, 0, VK_SHADER_STAGE_TESSELLATION_EVALUATION_BIT, load("rt.tese.spv"), "main"},
    {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, 0, 0, VK_SHADER_STAGE_FRAGMENT_BIT, load("rt.frag.spv"), "main"}};
  VkVertexInputBindingDescription vbd = {0, 8, VK_VERTEX_INPUT_RATE_VERTEX}; VkVertexInputAttributeDescription vad = {0, 0, VK_FORMAT_R32G32_SFLOAT, 0};
  VkPipelineVertexInputStateCreateInfo vis = {VK_STRUCTURE_TYPE_PIPELINE_VERTEX_INPUT_STATE_CREATE_INFO, 0, 0, 1, &vbd, 1, &vad};
  VkPipelineInputAssemblyStateCreateInfo ias = {VK_STRUCTURE_TYPE_PIPELINE_INPUT_ASSEMBLY_STATE_CREATE_INFO, 0, 0, VK_PRIMITIVE_TOPOLOGY_PATCH_LIST};
  VkPipelineTessellationStateCreateInfo ts = {VK_STRUCTURE_TYPE_PIPELINE_TESSELLATION_STATE_CREATE_INFO, 0, 0, 3};
  VkViewport vp = {0, 0, W, W, 0, 1}; VkRect2D sc = {{0, 0}, {W, W}};
  VkPipelineViewportStateCreateInfo vps = {VK_STRUCTURE_TYPE_PIPELINE_VIEWPORT_STATE_CREATE_INFO, 0, 0, 1, &vp, 1, &sc};
  VkPipelineRasterizationStateCreateInfo rs = {VK_STRUCTURE_TYPE_PIPELINE_RASTERIZATION_STATE_CREATE_INFO}; rs.polygonMode = VK_POLYGON_MODE_FILL; rs.cullMode = VK_CULL_MODE_NONE; rs.lineWidth = 1;
  VkPipelineMultisampleStateCreateInfo ms = {VK_STRUCTURE_TYPE_PIPELINE_MULTISAMPLE_STATE_CREATE_INFO}; ms.rasterizationSamples = VK_SAMPLE_COUNT_1_BIT;
  VkPipelineColorBlendAttachmentState cba = {0}; cba.colorWriteMask = 0xf;
  VkPipelineColorBlendStateCreateInfo cb = {VK_STRUCTURE_TYPE_PIPELINE_COLOR_BLEND_STATE_CREATE_INFO}; cb.attachmentCount = 1; cb.pAttachments = &cba;
  VkPipelineLayoutCreateInfo pli = {VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO}; VkPipelineLayout pl; CK(vkCreatePipelineLayout(dev, &pli, 0, &pl));
  VkFormat cf = VK_FORMAT_R8G8B8A8_UNORM; VkPipelineRenderingCreateInfo pr = {VK_STRUCTURE_TYPE_PIPELINE_RENDERING_CREATE_INFO, 0, 0, 1, &cf};
  VkGraphicsPipelineCreateInfo gp = {VK_STRUCTURE_TYPE_GRAPHICS_PIPELINE_CREATE_INFO, &pr, 0, 4, st, &vis, &ias, &ts, &vps, &rs, &ms, 0, &cb, 0, pl};
  VkPipeline pipe; CK(vkCreateGraphicsPipelines(dev, 0, 1, &gp, 0, &pipe));
  VkCommandPoolCreateInfo cpi = {VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, 0, VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT, 0}; VkCommandPool pool; CK(vkCreateCommandPool(dev, &cpi, 0, &pool));
  VkCommandBufferAllocateInfo cai = {VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, 0, pool, VK_COMMAND_BUFFER_LEVEL_PRIMARY, 1}; VkCommandBuffer c; CK(vkAllocateCommandBuffers(dev, &cai, &c));
  VkQueryPoolCreateInfo qpi = {VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO, 0, 0, VK_QUERY_TYPE_OCCLUSION, 1};
  VkQueryPool qp; CK(vkCreateQueryPool(dev, &qpi, 0, &qp));
  int fails = 0;
  for (int round = 0; round < 2; round++) {   // twice: the second round reuses the slot after vkCmdResetQueryPool
    VkCommandBufferBeginInfo bi = {VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO}; CK(vkResetCommandBuffer(c, 0)); CK(vkBeginCommandBuffer(c, &bi));
    vkCmdResetQueryPool(c, qp, 0, 1);
    VkImageMemoryBarrier b1 = {VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER, 0, 0, VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT, VK_IMAGE_LAYOUT_UNDEFINED, VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL, ~0u, ~0u, img, {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1}};
    vkCmdPipelineBarrier(c, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT, 0, 0, 0, 0, 0, 1, &b1);
    VkRenderingAttachmentInfo ra = {VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO, 0, view, VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL}; ra.loadOp = VK_ATTACHMENT_LOAD_OP_CLEAR; ra.storeOp = VK_ATTACHMENT_STORE_OP_STORE;
    VkRenderingInfo ri = {VK_STRUCTURE_TYPE_RENDERING_INFO, 0, 0, sc, 1, 0, 1, &ra};
    vkCmdBeginRendering(c, &ri); vkCmdBindPipeline(c, VK_PIPELINE_BIND_POINT_GRAPHICS, pipe);
    VkDeviceSize zero = 0; vkCmdBindVertexBuffers(c, 0, 1, &vb.b, &zero); vkCmdBindIndexBuffer(c, ib.b, 0, VK_INDEX_TYPE_UINT16);
    vkCmdBeginQuery(c, qp, 0, VK_QUERY_CONTROL_PRECISE_BIT);
    vkCmdDraw(c, 3, 16, 0, 0);        // tessellated: compute pre-pass, a new render encoder
    vkCmdDraw(c, 3, 16, 0, 0);        // and again
    vkCmdEndQuery(c, qp, 0);
    vkCmdEndRendering(c);
    CK(vkEndCommandBuffer(c)); VkSubmitInfo si = {VK_STRUCTURE_TYPE_SUBMIT_INFO, 0, 0, 0, 0, 1, &c}; CK(vkQueueSubmit(q, 1, &si, 0)); CK(vkQueueWaitIdle(q));
    uint64_t got = 0; CK(vkGetQueryPoolResults(dev, qp, 0, 1, sizeof got, &got, sizeof got, VK_QUERY_RESULT_64_BIT | VK_QUERY_RESULT_WAIT_BIT));
    const uint64_t want = 2ull * 16 * 16 * 16;
    printf("round %d: occlusion samples %llu (reference %llu): %s\n", round, (unsigned long long)got, (unsigned long long)want, got == want ? "ok" : "MISMATCH");
    fails += got != want;
  }
  printf("%s\n", fails ? "RESULT: FAIL" : "RESULT: PASS"); return fails ? 1 : 0;
}
