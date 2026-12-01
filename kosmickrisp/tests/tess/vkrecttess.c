// KosmicKrisp patch 0046 (NPS5_KK_TESS_EXACT_GRIDS): rect lists as Kyty draws them (patch list of 3 control points, a control stage that makes the 4th
// corner, quads domain) through KosmicKrisp's tessellation emulation, instanced, in every draw form:
//   0 direct  1 direct indexed  2 indirect  3 indirect indexed  4 indirect indexed, 1 instance  5 indirect indexed, count 4
//   6 direct indexed, count 4 (a count that is not a multiple of the patch size: the leftover vertex is ignored)
// 16 instances draw one 16x16 rect each into a 4x4 grid of a 128x128 target; the picture is compared with a CPU reference.
// usage: VK_DRIVER_FILES=<kk icd json> NPS5_KK_TESS_EXACT_GRIDS=1 ./vkrecttess [dump prefix]     exit 0 = every form matches
// (run from the directory holding rt.*.spv; run.sh does that)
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
  const char *dump = argc > 1 ? argv[1] : NULL;
  VkApplicationInfo app = {VK_STRUCTURE_TYPE_APPLICATION_INFO, 0, "vkrecttess", 1, 0, 0, VK_API_VERSION_1_3};
  const char *iext[] = {"VK_KHR_portability_enumeration"};
  VkInstanceCreateInfo ici = {VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO, 0, VK_INSTANCE_CREATE_ENUMERATE_PORTABILITY_BIT_KHR, &app, 0, 0, 1, iext};
  VkInstance inst; if (vkCreateInstance(&ici, 0, &inst) != VK_SUCCESS) { ici.flags = 0; ici.enabledExtensionCount = 0; CK(vkCreateInstance(&ici, 0, &inst)); }
  uint32_t n = 1; vkEnumeratePhysicalDevices(inst, &n, &pd); if (!n) { printf("no device\n"); return 2; }
  VkPhysicalDeviceProperties pp; vkGetPhysicalDeviceProperties(pd, &pp); printf("device: %s\n", pp.deviceName);
  vkGetPhysicalDeviceMemoryProperties(pd, &mp);
  float prio = 1; VkDeviceQueueCreateInfo qi = {VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO, 0, 0, 0, 1, &prio};
  VkPhysicalDeviceVulkan13Features f13 = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_3_FEATURES}; f13.dynamicRendering = 1;
  VkPhysicalDeviceFeatures2 f2 = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_FEATURES_2, &f13}; f2.features.tessellationShader = 1;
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
  Buf ind = mkbuf(256, VK_BUFFER_USAGE_INDIRECT_BUFFER_BIT);
  Buf rb = mkbuf(W * W * 4, VK_BUFFER_USAGE_TRANSFER_DST_BIT);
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
  static const char *names[7] = {"direct", "direct indexed", "indirect", "indirect indexed", "indirect indexed, 1 instance", "indirect indexed, count 4", "direct indexed, count 4"};
  int bad_forms = 0; VkImageLayout layout = VK_IMAGE_LAYOUT_UNDEFINED;
  for (int form = 0; form < 7; form++) {
    uint32_t inst_n = form == 4 ? 1 : 16, count = form >= 5 ? 4 : 3;
    uint32_t *a = ind.p; memset(a, 0, 256);
    if (form == 2) { a[0] = count; a[1] = inst_n; a[2] = 0; a[3] = 0; }
    if (form >= 3 && form != 6) { a[0] = count; a[1] = inst_n; a[2] = 0; a[3] = 0; a[4] = 0; }
    VkCommandBufferBeginInfo bi = {VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO}; CK(vkResetCommandBuffer(c, 0)); CK(vkBeginCommandBuffer(c, &bi));
    VkImageMemoryBarrier b1 = {VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER, 0, 0, VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT, layout, VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL, ~0u, ~0u, img, {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1}};
    vkCmdPipelineBarrier(c, VK_PIPELINE_STAGE_ALL_COMMANDS_BIT, VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT, 0, 0, 0, 0, 0, 1, &b1);
    VkRenderingAttachmentInfo ra = {VK_STRUCTURE_TYPE_RENDERING_ATTACHMENT_INFO, 0, view, VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL}; ra.loadOp = VK_ATTACHMENT_LOAD_OP_CLEAR; ra.storeOp = VK_ATTACHMENT_STORE_OP_STORE;
    VkRenderingInfo ri = {VK_STRUCTURE_TYPE_RENDERING_INFO, 0, 0, sc, 1, 0, 1, &ra};
    vkCmdBeginRendering(c, &ri); vkCmdBindPipeline(c, VK_PIPELINE_BIND_POINT_GRAPHICS, pipe);
    VkDeviceSize zero = 0; vkCmdBindVertexBuffers(c, 0, 1, &vb.b, &zero); vkCmdBindIndexBuffer(c, ib.b, 0, VK_INDEX_TYPE_UINT16);
    if (form == 0) vkCmdDraw(c, 3, inst_n, 0, 0);
    else if (form == 1 || form == 6) vkCmdDrawIndexed(c, count, inst_n, 0, 0, 0);
    else if (form == 2) vkCmdDrawIndirect(c, ind.b, 0, 1, 16);
    else vkCmdDrawIndexedIndirect(c, ind.b, 0, 1, 20);
    vkCmdEndRendering(c);
    VkImageMemoryBarrier b2 = b1; b2.srcAccessMask = VK_ACCESS_COLOR_ATTACHMENT_WRITE_BIT; b2.dstAccessMask = VK_ACCESS_TRANSFER_READ_BIT; b2.oldLayout = VK_IMAGE_LAYOUT_COLOR_ATTACHMENT_OPTIMAL; b2.newLayout = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL;
    vkCmdPipelineBarrier(c, VK_PIPELINE_STAGE_COLOR_ATTACHMENT_OUTPUT_BIT, VK_PIPELINE_STAGE_TRANSFER_BIT, 0, 0, 0, 0, 0, 1, &b2);
    VkBufferImageCopy bc = {0, 0, 0, {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {0, 0, 0}, {W, W, 1}};
    vkCmdCopyImageToBuffer(c, img, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, rb.b, 1, &bc); layout = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL;
    CK(vkEndCommandBuffer(c)); VkSubmitInfo si = {VK_STRUCTURE_TYPE_SUBMIT_INFO, 0, 0, 0, 0, 1, &c}; CK(vkQueueSubmit(q, 1, &si, 0)); CK(vkQueueWaitIdle(q));
    // reference: instance i covers the 16x16 pixels in the middle of grid cell (i % 4, i / 4), colour (255, round(255 (i + 1) / 16), 0, 255)
    const uint8_t *px = rb.p; int wrong = 0, lit = 0, want_lit = 0;
    for (int y = 0; y < W; y++) for (int x = 0; x < W; x++) {
      int cx = x / 32, cy = y / 32, i = cy * 4 + cx; int in = (x % 32) >= 8 && (x % 32) < 24 && (y % 32) >= 8 && (y % 32) < 24 && i < (int)inst_n;
      const uint8_t *p = px + (y * W + x) * 4; int g = (int)lround(255.0 * (i + 1) / 16.0);
      int ok = in ? (p[0] == 255 && abs(p[1] - g) <= 1 && p[2] == 0 && p[3] == 255) : (p[0] == 0 && p[1] == 0 && p[2] == 0);
      wrong += !ok; lit += p[0] != 0 || p[1] != 0 || p[2] != 0; want_lit += in;
    }
    printf("form %d (%s): %s, wrong pixels %d, lit %d (reference %d)\n", form, names[form], wrong ? "MISMATCH" : "ok", wrong, lit, want_lit); bad_forms += wrong != 0;
    if (dump) { char path[512]; snprintf(path, sizeof path, "%s_form%d.ppm", dump, form); FILE *f = fopen(path, "wb"); if (f) { fprintf(f, "P6\n%d %d\n255\n", W, W); for (int i = 0; i < W * W; i++) fwrite(px + i * 4, 1, 3, f); fclose(f); } }
  }
  printf("%s\n", bad_forms ? "RESULT: FAIL" : "RESULT: PASS"); return bad_forms ? 1 : 0;
}
