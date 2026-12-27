// The engine's reference: carries out the same scene (scene.h) on the processor, with the same shaders, which slangc
// has turned into C++. The tests hold the card to it. It is slow and nothing renders with it.
//   reelwrightProcessor run <scene> <kernels>     kernels is the folder of the .dll files
#include "scene.h"
#include <atomic>
#include <thread>

struct View { void* data; size_t count; };
struct Range { uint32_t start[3], end[3]; };
typedef void (*Kernel)(Range*, void*, void*);
// As common.slang declares them: the numbers, then the slots in their order.
struct Bound { void* numbers; View slots[slotCount - 1]; };
static const size_t strides[slotCount - 1] = {16, 16, 16, 16, 16, 4, 4, 4, 4};

int main(int count, char** words) {
  _setmode(_fileno(stdout), _O_BINARY);
  if (count != 4 || std::string(words[1]) != "run") fail("usage: reelwrightProcessor run <scene> <kernels>");
  Scene scene = readScene(words[2]);
  openStreams(scene);
  std::map<std::string, Kernel> kernels;
  for (auto& pass : scene.passes) {
    if (kernels.count(pass.kernel)) continue;
    HMODULE module = LoadLibraryW((std::filesystem::u8path(words[3]) / (pass.kernel + ".dll")).c_str());
    kernels[pass.kernel] = module ? (Kernel)GetProcAddress(module, "work") : nullptr;
    if (!kernels[pass.kernel]) fail("the reference has no kernel " + pass.kernel);
  }
  std::vector<std::vector<char>> buffers;
  for (uint64_t bytes : scene.buffers) buffers.emplace_back(size_t(bytes));
  for (auto& fill : scene.fills) memcpy(buffers[fill.buffer].data(), scene.data.data() + fill.offset, size_t(fill.bytes));
  std::vector<char> unused(256);
  for (uint64_t frame = 0; frame < scene.frames; frame++) {
    for (size_t place = 0; place < scene.streams.size(); place++) {
      auto& stream = scene.streams[place];
      if (frame && !stream.every) continue;
      readFrame(stream, buffers[stream.buffer].data(), frame);
      tellFrame(place, frame, buffers[stream.buffer].data(), stream.bytes);
    }
    for (auto& change : scene.changes) memcpy(buffers[change.buffer].data(), scene.data.data() + change.offset + frame * change.stride, size_t(change.bytes));
    for (auto& pass : scene.passes) {
      std::vector<char> numbers(size_t(std::max<uint64_t>(pass.bytes, 16)));
      memcpy(numbers.data(), scene.data.data() + pass.offset + frame * pass.stride, size_t(pass.bytes));
      Bound bound{numbers.data()};
      for (int slot = 0; slot < slotCount - 1; slot++) bound.slots[slot] = {unused.data(), unused.size() / strides[slot]};
      for (auto& [slot, buffer] : pass.bound) bound.slots[slot - 1] = {buffers[buffer].data(), buffers[buffer].size() / strides[slot - 1]};
      std::atomic<uint32_t> next{0};
      std::vector<std::thread> workers;
      for (unsigned worker = 0; worker < std::max(1u, std::thread::hardware_concurrency()); worker++)
        workers.emplace_back([&] { for (uint32_t row; (row = next++) < pass.groups[1];) {
          Range range{{0, row, 0}, {pass.groups[0], row + 1, pass.groups[2]}};
          kernels[pass.kernel](&range, nullptr, &bound);
        } });
      for (auto& worker : workers) worker.join();
    }
    writeFrame(buffers[size_t(scene.output)].data(), scene.outputBytes);
  }
  return fflush(stdout) ? 1 : 0;
}
