// The engine on a graphics card: carries out a scene (scene.h) with Vulkan compute.
//   reelwrightEngine describe                     the card it would use: name, driver, memory
//   reelwrightEngine run <scene> <kernels>        works the scene through; kernels is the folder of the .spv files
#include "scene.h"
#include <vulkan/vulkan.h>

static std::string said(VkResult result) {
  switch (result) {
    case VK_ERROR_OUT_OF_DEVICE_MEMORY: return "the graphics card has no memory left for this picture";
    case VK_ERROR_OUT_OF_HOST_MEMORY: return "this machine has no memory left for this picture";
    case VK_ERROR_DEVICE_LOST: return "the graphics card was lost while it worked (its driver was reset or updated, or a pass took too long)";
    case VK_ERROR_INCOMPATIBLE_DRIVER: return "the graphics card's driver has no Vulkan 1.2";
    default: return "Vulkan answered " + std::to_string(int(result));
  }
}
#define CHECK(call) do { VkResult answer = (call); if (answer != VK_SUCCESS) fail(said(answer) + " (" #call ")"); } while (0)

struct Card {
  VkInstance instance; VkPhysicalDevice physical; VkDevice device; VkQueue queue; uint32_t family;
  VkPhysicalDeviceProperties properties; VkPhysicalDeviceDriverProperties driver; VkPhysicalDeviceMemoryProperties memories;
  uint64_t memory = 0;
};
struct Buffer { VkBuffer buffer = nullptr; VkDeviceMemory memory = nullptr; uint64_t bytes = 0; char* mapped = nullptr; };

static Card findCard() {
  Card card{};
  VkApplicationInfo application{VK_STRUCTURE_TYPE_APPLICATION_INFO};
  application.apiVersion = VK_API_VERSION_1_2;
  VkInstanceCreateInfo wanted{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
  wanted.pApplicationInfo = &application;
  CHECK(vkCreateInstance(&wanted, nullptr, &card.instance));
  uint32_t count = 0;
  CHECK(vkEnumeratePhysicalDevices(card.instance, &count, nullptr));
  std::vector<VkPhysicalDevice> found(count);
  if (count) CHECK(vkEnumeratePhysicalDevices(card.instance, &count, found.data()));
  // Of several cards the one with the most memory of its own.
  for (auto physical : found) {
    VkPhysicalDeviceProperties properties;
    vkGetPhysicalDeviceProperties(physical, &properties);
    if (properties.deviceType == VK_PHYSICAL_DEVICE_TYPE_CPU || properties.apiVersion < VK_API_VERSION_1_2) continue;
    uint32_t families = 0;
    vkGetPhysicalDeviceQueueFamilyProperties(physical, &families, nullptr);
    std::vector<VkQueueFamilyProperties> kinds(families);
    vkGetPhysicalDeviceQueueFamilyProperties(physical, &families, kinds.data());
    uint32_t family = 0;
    while (family < families && !(kinds[family].queueFlags & VK_QUEUE_COMPUTE_BIT && kinds[family].timestampValidBits)) family++;
    VkPhysicalDeviceMemoryProperties memories;
    vkGetPhysicalDeviceMemoryProperties(physical, &memories);
    uint64_t own = 0;
    for (uint32_t heap = 0; heap < memories.memoryHeapCount; heap++)
      if (memories.memoryHeaps[heap].flags & VK_MEMORY_HEAP_DEVICE_LOCAL_BIT) own = std::max(own, uint64_t(memories.memoryHeaps[heap].size));
    if (family == families || own <= card.memory) continue;
    card.physical = physical; card.properties = properties; card.memories = memories; card.memory = own; card.family = family;
  }
  if (!card.physical) fail("this machine has no graphics card that computes with Vulkan 1.2, which the compositing engine needs");
  card.driver = {VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_DRIVER_PROPERTIES};
  VkPhysicalDeviceProperties2 more{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_PROPERTIES_2, &card.driver};
  vkGetPhysicalDeviceProperties2(card.physical, &more);
  return card;
}

static void openCard(Card& card) {
  float priority = 1;
  VkDeviceQueueCreateInfo queue{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO, nullptr, 0, card.family, 1, &priority};
  VkDeviceCreateInfo wanted{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};
  wanted.queueCreateInfoCount = 1; wanted.pQueueCreateInfos = &queue;
  CHECK(vkCreateDevice(card.physical, &wanted, nullptr, &card.device));
  vkGetDeviceQueue(card.device, card.family, 0, &card.queue);
}

enum Where { onCard, toCard, fromCard };

static Buffer makeBuffer(const Card& card, uint64_t bytes, Where where, bool numbers = false) {
  Buffer made; made.bytes = bytes;
  if (bytes > card.properties.limits.maxStorageBufferRange) fail("a picture of the scene takes " + std::to_string(bytes) + " bytes, more than the graphics card takes in one piece");
  VkBufferCreateInfo wanted{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};
  wanted.size = bytes;
  wanted.usage = VK_BUFFER_USAGE_TRANSFER_SRC_BIT | VK_BUFFER_USAGE_TRANSFER_DST_BIT | (numbers ? VK_BUFFER_USAGE_UNIFORM_BUFFER_BIT : VK_BUFFER_USAGE_STORAGE_BUFFER_BIT);
  CHECK(vkCreateBuffer(card.device, &wanted, nullptr, &made.buffer));
  VkMemoryRequirements needed;
  vkGetBufferMemoryRequirements(card.device, made.buffer, &needed);
  VkMemoryPropertyFlags flags = where == onCard ? VK_MEMORY_PROPERTY_DEVICE_LOCAL_BIT : VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT
    | VK_MEMORY_PROPERTY_HOST_COHERENT_BIT | (where == fromCard ? VK_MEMORY_PROPERTY_HOST_CACHED_BIT : 0);
  uint32_t kind = 0;
  while (kind < card.memories.memoryTypeCount && !((needed.memoryTypeBits >> kind & 1) && (card.memories.memoryTypes[kind].propertyFlags & flags) == flags)) kind++;
  if (kind == card.memories.memoryTypeCount) fail("the graphics card offers no memory of a kind the engine needs");
  VkMemoryAllocateInfo taken{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO, nullptr, needed.size, kind};
  CHECK(vkAllocateMemory(card.device, &taken, nullptr, &made.memory));
  CHECK(vkBindBufferMemory(card.device, made.buffer, made.memory, 0));
  if (where != onCard) CHECK(vkMapMemory(card.device, made.memory, 0, VK_WHOLE_SIZE, 0, (void**)&made.mapped));
  return made;
}

static void barrier(VkCommandBuffer commands) {
  VkMemoryBarrier all{VK_STRUCTURE_TYPE_MEMORY_BARRIER, nullptr, VK_ACCESS_SHADER_WRITE_BIT | VK_ACCESS_TRANSFER_WRITE_BIT,
    VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_SHADER_WRITE_BIT | VK_ACCESS_TRANSFER_READ_BIT | VK_ACCESS_TRANSFER_WRITE_BIT};
  VkPipelineStageFlags stages = VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT | VK_PIPELINE_STAGE_TRANSFER_BIT;
  vkCmdPipelineBarrier(commands, stages, stages, 0, 1, &all, 0, nullptr, 0, nullptr);
}

static int describe() {
  Card card = findCard();
  printf("%s\n%s %s\n%llu\n", card.properties.deviceName, card.driver.driverName, card.driver.driverInfo, card.memory);
  return 0;
}

static int run(const std::string& scenePath, const std::string& kernelFolder) {
  Scene scene = readScene(scenePath);
  Card card = findCard();
  openCard(card);
  openStreams(scene);
  VkDevice device = card.device;

  std::vector<VkDescriptorSetLayoutBinding> slots(slotCount);
  for (int slot = 0; slot < slotCount; slot++)
    slots[slot] = {uint32_t(slot), slot ? VK_DESCRIPTOR_TYPE_STORAGE_BUFFER : VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC, 1, VK_SHADER_STAGE_COMPUTE_BIT, nullptr};
  VkDescriptorSetLayoutCreateInfo slotsWanted{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_LAYOUT_CREATE_INFO, nullptr, 0, slotCount, slots.data()};
  VkDescriptorSetLayout slotLayout;
  CHECK(vkCreateDescriptorSetLayout(device, &slotsWanted, nullptr, &slotLayout));
  VkPipelineLayoutCreateInfo layoutWanted{VK_STRUCTURE_TYPE_PIPELINE_LAYOUT_CREATE_INFO, nullptr, 0, 1, &slotLayout};
  VkPipelineLayout layout;
  CHECK(vkCreatePipelineLayout(device, &layoutWanted, nullptr, &layout));

  std::map<std::string, VkPipeline> kernels;
  for (auto& pass : scene.passes) {
    if (kernels.count(pass.kernel)) continue;
    auto code = wholeFile(kernelFolder + "/" + pass.kernel + ".spv");
    VkShaderModuleCreateInfo moduleWanted{VK_STRUCTURE_TYPE_SHADER_MODULE_CREATE_INFO, nullptr, 0, code.size(), (uint32_t*)code.data()};
    VkShaderModule module;
    CHECK(vkCreateShaderModule(device, &moduleWanted, nullptr, &module));
    VkComputePipelineCreateInfo wanted{VK_STRUCTURE_TYPE_COMPUTE_PIPELINE_CREATE_INFO};
    wanted.layout = layout;
    wanted.stage = {VK_STRUCTURE_TYPE_PIPELINE_SHADER_STAGE_CREATE_INFO, nullptr, 0, VK_SHADER_STAGE_COMPUTE_BIT, module, "main", nullptr};
    CHECK(vkCreateComputePipelines(device, nullptr, 1, &wanted, nullptr, &kernels[pass.kernel]));
  }

  std::vector<Buffer> buffers;
  for (uint64_t bytes : scene.buffers) buffers.push_back(makeBuffer(card, bytes, onCard));
  // What goes to the card on a frame lies in one buffer this machine writes: the streams, the changes, the numbers.
  uint64_t align = std::max<uint64_t>(card.properties.limits.minUniformBufferOffsetAlignment, 16);
  auto aligned = [&](uint64_t bytes) { return (bytes + align - 1) / align * align; };
  uint64_t staged = 0, numbered = 0, filled = 4;
  std::vector<uint64_t> streamAt, changeAt, numbersAt;
  for (auto& stream : scene.streams) { streamAt.push_back(staged); staged += aligned(stream.bytes); }
  for (auto& change : scene.changes) { changeAt.push_back(staged); staged += aligned(change.bytes); }
  for (auto& pass : scene.passes) { numbersAt.push_back(numbered); numbered += aligned(std::max<uint64_t>(pass.bytes, 16)); }
  for (auto& fill : scene.fills) filled = std::max(filled, fill.bytes);
  Buffer staging = makeBuffer(card, std::max<uint64_t>(staged, 4), toCard), back = makeBuffer(card, std::max<uint64_t>(scene.outputBytes, 4), fromCard);
  Buffer numbers = makeBuffer(card, std::max<uint64_t>(numbered, 65536), toCard, true);

  VkCommandPoolCreateInfo poolWanted{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO, nullptr, VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT, card.family};
  VkCommandPool pool;
  CHECK(vkCreateCommandPool(device, &poolWanted, nullptr, &pool));
  VkCommandBufferAllocateInfo commandsWanted{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, nullptr, pool, VK_COMMAND_BUFFER_LEVEL_PRIMARY, 1};
  VkCommandBuffer commands;
  CHECK(vkAllocateCommandBuffers(device, &commandsWanted, &commands));
  VkFenceCreateInfo fenceWanted{VK_STRUCTURE_TYPE_FENCE_CREATE_INFO};
  VkFence fence;
  CHECK(vkCreateFence(device, &fenceWanted, nullptr, &fence));
  VkCommandBufferBeginInfo begin{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
  auto finish = [&] {
    CHECK(vkEndCommandBuffer(commands));
    VkSubmitInfo work{VK_STRUCTURE_TYPE_SUBMIT_INFO};
    work.commandBufferCount = 1; work.pCommandBuffers = &commands;
    CHECK(vkQueueSubmit(card.queue, 1, &work, fence));
    CHECK(vkWaitForFences(device, 1, &fence, VK_TRUE, UINT64_MAX));
    CHECK(vkResetFences(device, 1, &fence));
  };

  CHECK(vkBeginCommandBuffer(commands, &begin));
  for (auto& buffer : buffers) vkCmdFillBuffer(commands, buffer.buffer, 0, VK_WHOLE_SIZE, 0);
  finish();
  if (!scene.fills.empty()) {
    Buffer once = makeBuffer(card, filled, toCard);
    for (auto& fill : scene.fills) {
      memcpy(once.mapped, scene.data.data() + fill.offset, size_t(fill.bytes));
      CHECK(vkBeginCommandBuffer(commands, &begin));
      VkBufferCopy copied{0, 0, fill.bytes};
      vkCmdCopyBuffer(commands, once.buffer, buffers[fill.buffer].buffer, 1, &copied);
      finish();
    }
    vkDestroyBuffer(device, once.buffer, nullptr); vkFreeMemory(device, once.memory, nullptr);
  }

  // What is bound to a pass never changes; its numbers lie at an offset of their own.
  uint32_t passes = uint32_t(scene.passes.size());
  std::vector<VkDescriptorSet> sets(passes);
  if (passes) {
    VkDescriptorPoolSize sizes[2] = {{VK_DESCRIPTOR_TYPE_UNIFORM_BUFFER_DYNAMIC, passes}, {VK_DESCRIPTOR_TYPE_STORAGE_BUFFER, passes * slotCount}};
    VkDescriptorPoolCreateInfo setsWanted{VK_STRUCTURE_TYPE_DESCRIPTOR_POOL_CREATE_INFO, nullptr, 0, passes, 2, sizes};
    VkDescriptorPool setPool;
    CHECK(vkCreateDescriptorPool(device, &setsWanted, nullptr, &setPool));
    std::vector<VkDescriptorSetLayout> layouts(passes, slotLayout);
    VkDescriptorSetAllocateInfo allotted{VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO, nullptr, setPool, passes, layouts.data()};
    CHECK(vkAllocateDescriptorSets(device, &allotted, sets.data()));
    Buffer unused = makeBuffer(card, 256, onCard);
    for (uint32_t place = 0; place < passes; place++) {
      VkDescriptorBufferInfo bound[slotCount]; VkWriteDescriptorSet writes[slotCount];
      bound[0] = {numbers.buffer, 0, aligned(std::max<uint64_t>(scene.passes[place].bytes, 16))};
      for (int slot = 1; slot < slotCount; slot++) bound[slot] = {unused.buffer, 0, VK_WHOLE_SIZE};
      for (auto& [slot, buffer] : scene.passes[place].bound) bound[slot].buffer = buffers[buffer].buffer;
      for (int slot = 0; slot < slotCount; slot++)
        writes[slot] = {VK_STRUCTURE_TYPE_WRITE_DESCRIPTOR_SET, nullptr, sets[place], uint32_t(slot), 0, 1, slots[slot].descriptorType, nullptr, &bound[slot], nullptr};
      vkUpdateDescriptorSets(device, slotCount, writes, 0, nullptr);
    }
  }

  for (uint64_t frame = 0; frame < scene.frames; frame++) {
    CHECK(vkBeginCommandBuffer(commands, &begin));
    for (size_t place = 0; place < scene.streams.size(); place++) {
      auto& stream = scene.streams[place];
      if (frame && !stream.every) continue;
      readFrame(stream, staging.mapped + streamAt[place], frame);
      tellFrame(place, frame, staging.mapped + streamAt[place], stream.bytes);
      VkBufferCopy copied{streamAt[place], 0, stream.bytes};
      vkCmdCopyBuffer(commands, staging.buffer, buffers[stream.buffer].buffer, 1, &copied);
    }
    for (size_t place = 0; place < scene.changes.size(); place++) {
      auto& change = scene.changes[place];
      if (frame && !change.stride) continue;
      memcpy(staging.mapped + changeAt[place], scene.data.data() + change.offset + frame * change.stride, size_t(change.bytes));
      VkBufferCopy copied{changeAt[place], 0, change.bytes};
      vkCmdCopyBuffer(commands, staging.buffer, buffers[change.buffer].buffer, 1, &copied);
    }
    barrier(commands);
    for (uint32_t place = 0; place < passes; place++) {
      auto& pass = scene.passes[place];
      memcpy(numbers.mapped + numbersAt[place], scene.data.data() + pass.offset + frame * pass.stride, size_t(pass.bytes));
      uint32_t at = uint32_t(numbersAt[place]);
      vkCmdBindPipeline(commands, VK_PIPELINE_BIND_POINT_COMPUTE, kernels[pass.kernel]);
      vkCmdBindDescriptorSets(commands, VK_PIPELINE_BIND_POINT_COMPUTE, layout, 0, 1, &sets[place], 1, &at);
      vkCmdDispatch(commands, pass.groups[0], pass.groups[1], pass.groups[2]);
      barrier(commands);
    }
    VkBufferCopy copied{0, 0, scene.outputBytes};
    vkCmdCopyBuffer(commands, buffers[size_t(scene.output)].buffer, back.buffer, 1, &copied);
    finish();
    writeFrame(back.mapped, scene.outputBytes);
  }
  if (fflush(stdout)) fail("what the engine puts out was not taken");
  // Nothing is torn down: the process ends, and Windows and the driver take everything back.
  TerminateProcess(GetCurrentProcess(), 0);
  return 0;
}

int main(int count, char** words) {
  _setmode(_fileno(stdout), _O_BINARY);
  std::string what = count > 1 ? words[1] : "";
  if (what == "describe" && count == 2) { _setmode(_fileno(stdout), _O_TEXT); return describe(); }
  if (what == "run" && count == 4) return run(words[2], words[3]);
  fail("usage: reelwrightEngine describe | run <scene> <kernels>");
}
