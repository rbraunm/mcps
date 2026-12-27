// The scene the engine is handed: a text file of lines, checked whole before anything runs, and a file of bytes beside
// it. Numbers are whole and in decimal. The first line states the version; the order of the others is the order of work
// on every frame: streams are read, then changes are copied, then passes run, then the output is written.
//
//   reelwrightScene 1
//   bytes <path> <size>                                  the file of constant and per-frame data
//   frames <count>                                       frames worked through
//   buffer <bytes>                                       a buffer of the card, numbered from 0 as they come, zeroed
//   fill <buffer> <offset> <bytes>                       once: a buffer's first bytes from the data
//   stream <buffer> <bytes> <every> handle:<number>      a frame's bytes read on every frame or (every 0) on the first
//                                                        alone, from a pipe the engine was given
//   change <buffer> <offset> <bytes> <stride>            on every frame: the buffer's first bytes from the data at offset +
//                                                        frame * stride
//   pass <kernel> <x> <y> <z> <offset> <bytes> <stride> <slot>=<buffer> ...
//                                                        groups to run, the kernel's numbers in the data, and what is bound
//   passOnce ...                                         the same, on the first frame alone: what it writes stays as it is
//   output <buffer> <bytes>                              written into the output's pipe after a frame's passes; one
#pragma once
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <map>
#include <sstream>
#include <string>
#include <vector>
#define NOMINMAX
#include <algorithm>
#include <fcntl.h>
#include <io.h>
#include <windows.h>

static const int sceneVersion = 1;
static const int slotCount = 10;

struct Failure { std::string why; };
[[noreturn]] inline void fail(const std::string& why) { throw Failure{why}; }

struct Fill { uint32_t buffer; uint64_t offset, bytes; };
struct Stream { uint32_t buffer; uint64_t bytes; bool every; std::string path; HANDLE handle; };
struct Change { uint32_t buffer; uint64_t offset, bytes, stride; };
struct Pass { std::string kernel; uint32_t groups[3]; uint64_t offset, bytes, stride; std::vector<std::pair<uint32_t, uint32_t>> bound; bool once = false; };

struct Scene {
  uint64_t frames = 0, outputBytes = 0;
  int64_t output = -1;
  std::vector<uint64_t> buffers;
  std::vector<Fill> fills;
  std::vector<Stream> streams;
  Scene() = default;
  Scene(const Scene&) = delete;
  Scene(Scene&&) = default;
  // The streams are the scene's own and closed with it, so that whoever sends into one learns that nobody takes it.
  ~Scene() { for (auto& stream : streams) if (stream.handle && stream.handle != INVALID_HANDLE_VALUE) CloseHandle(stream.handle); }
  std::vector<Change> changes;
  std::vector<Pass> passes;
  std::vector<char> data;
};

inline std::vector<char> wholeFile(const std::string& path) {
  std::ifstream in(std::filesystem::u8path(path), std::ios::binary | std::ios::ate);
  if (!in) fail("the engine cannot read " + path);
  std::vector<char> found(size_t(in.tellg()));
  in.seekg(0);
  in.read(found.data(), found.size());
  return found;
}

inline Scene readScene(const std::string& path) {
  Scene scene;
  auto text = wholeFile(path);
  std::istringstream lines(std::string(text.begin(), text.end()));
  std::string line;
  int number = 0;
  auto wrong = [&](const std::string& why) { fail("line " + std::to_string(number) + " of the scene " + why + ": " + line.substr(0, 200)); };
  auto inside = [&](uint64_t offset, uint64_t bytes, uint64_t stride) {
    uint64_t last = scene.frames ? scene.frames - 1 : 0;
    if (offset + stride * last + bytes > scene.data.size()) wrong("names data beyond the end of its file");
  };
  while (std::getline(lines, line)) {
    number++;
    if (!line.empty() && line.back() == '\r') line.pop_back();
    std::istringstream words(line);
    std::string kind;
    words >> kind;
    if (number == 1) {
      int version = 0;
      words >> version;
      if (kind != "reelwrightScene" || version != sceneVersion) wrong("is not the version " + std::to_string(sceneVersion) + " this engine reads");
      continue;
    }
    auto whole = [&]() { uint64_t value; if (!(words >> value)) wrong("lacks a whole number"); return value; };
    auto buffer = [&]() { uint64_t value = whole(); if (value >= scene.buffers.size()) wrong("names a buffer there is not"); return uint32_t(value); };
    auto rest = [&]() { std::string found; std::getline(words >> std::ws, found); return found; };
    if (kind == "bytes") {
      uint64_t size = whole();
      scene.data = wholeFile(rest());
      if (scene.data.size() != size) wrong("states another size than its data has, " + std::to_string(scene.data.size()));
    } else if (kind == "frames") {
      scene.frames = whole();
      if (!scene.frames) wrong("puts out no frame");
    } else if (kind == "buffer") {
      scene.buffers.push_back(whole());
      if (!scene.buffers.back() || scene.buffers.back() % 4) wrong("is of no whole number of words");
    } else if (kind == "fill") {
      Fill fill{buffer(), whole(), whole()};
      if (fill.bytes > scene.buffers[fill.buffer]) wrong("fills more than its buffer holds");
      inside(fill.offset, fill.bytes, 0); scene.fills.push_back(fill);
    } else if (kind == "stream") {
      Stream stream{buffer(), whole(), whole() != 0, rest(), nullptr};
      if (stream.path.rfind("handle:", 0) != 0) wrong("names no pipe");
      stream.handle = (HANDLE)_strtoui64(stream.path.c_str() + 7, nullptr, 10);
      if (stream.bytes > scene.buffers[stream.buffer]) wrong("reads more than its buffer holds");
      scene.streams.push_back(stream);
    } else if (kind == "change") {
      Change change{buffer(), whole(), whole(), whole()};
      if (change.bytes > scene.buffers[change.buffer] || change.bytes % 4) wrong("changes more than its buffer holds");
      inside(change.offset, change.bytes, change.stride); scene.changes.push_back(change);
    } else if (kind == "pass" || kind == "passOnce") {
      Pass pass;
      words >> pass.kernel;
      for (auto& groups : pass.groups) groups = uint32_t(whole());
      pass.offset = whole(); pass.bytes = whole(); pass.stride = whole();
      if (!pass.groups[0] || !pass.groups[1] || !pass.groups[2] || pass.bytes > 65536) wrong("runs nothing, or has too many numbers");
      inside(pass.offset, pass.bytes, pass.stride);
      std::string pair;
      while (words >> pair) {
        unsigned slot, bound;
        if (sscanf_s(pair.c_str(), "%u=%u", &slot, &bound) != 2 || slot < 1 || slot >= slotCount || bound >= scene.buffers.size())
          wrong("binds what there is not");
        pass.bound.push_back({slot, bound});
      }
      scene.passes.push_back(pass);
    } else if (kind == "output") {
      if (scene.output >= 0) wrong("is a second output");
      scene.output = buffer(); scene.outputBytes = whole();
      if (scene.outputBytes > scene.buffers[size_t(scene.output)]) wrong("puts out more than its buffer holds");
    } else {
      wrong("is of no kind this engine knows");
    }
  }
  if (!scene.frames || scene.output < 0) fail("the scene states no frames or no output");
  return scene;
}

inline void readFrame(const Stream& stream, void* into, uint64_t frame) {
  uint64_t held = 0;
  while (held < stream.bytes) {
    DWORD got = 0, want = DWORD(std::min<uint64_t>(stream.bytes - held, 1 << 26));
    if (!ReadFile(stream.handle, (char*)into + held, want, &got, nullptr) || !got)
      fail("the stream " + stream.path + " ended on frame " + std::to_string(frame) + ", " + std::to_string(held) + " bytes into it");
    held += got;
  }
}

// The checksum ffmpeg's showinfo gives a frame's bytes (Adler-32 counted from 0), by which what arrived is known to be
// what was sent.
inline uint32_t checksumOf(const void* from, uint64_t bytes) {
  const uint8_t* at = (const uint8_t*)from;
  uint32_t low = 0, high = 0;
  while (bytes) {
    uint64_t run = std::min<uint64_t>(bytes, 5552);
    bytes -= run;
    while (run--) { low += *at++; high += low; }
    low %= 65521; high %= 65521;
  }
  return high << 16 | low;
}

inline std::string frameTold(size_t stream, uint64_t frame, const void* from, uint64_t bytes) {
  char told[80];
  snprintf(told, sizeof told, "frame %zu %llu %08X", stream, (unsigned long long)frame, checksumOf(from, bytes));
  return told;
}

inline void writeFrame(HANDLE into, const void* from, uint64_t bytes) {
  uint64_t put = 0;
  while (put < bytes) {
    DWORD taken = 0, want = DWORD(std::min<uint64_t>(bytes - put, 1 << 26));
    if (!WriteFile(into, (const char*)from + put, want, &taken, nullptr) || !taken) fail("what the engine puts out was not taken");
    put += taken;
  }
}
