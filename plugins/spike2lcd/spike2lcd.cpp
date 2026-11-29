#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cstddef>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <Windows.h>

#include "ControllerPlugin.h"
#include "LoggingPlugin.h"
#include "padlcdframe.h"

namespace {
constexpr char vpxNamespace[] = "VPX";
using Pixels = std::array<unsigned char, PADLCD_FRAME_BYTES>;

const MsgPluginAPI* messages;
const LoggingPluginAPI* logging;
uint32_t endpoint;
unsigned int getDisplays, displaysChanged, gameStart, gameEnd;
std::atomic_bool active;
std::jthread reader;
std::mutex frameMutex;
Pixels pixels;
unsigned int frameId;
bool frameArrived, announced, pattern;

std::wstring framePath()
{
    constexpr wchar_t name[] = L"PAD_NATIVE_LCD";
    const DWORD capacity = GetEnvironmentVariableW(name, nullptr, 0);
    if (capacity == 0)
        return {};
    std::wstring path(capacity, L'\0');
    const DWORD length = GetEnvironmentVariableW(name, path.data(), capacity);
    if (length == 0 || length >= capacity)
        return {};
    path.resize(length);
    return path;
}

void readFrames(std::stop_token stop, const std::wstring& path)
{
    auto frame = std::make_unique<padlcd_frame>();
    uint64_t last = 0;
    while (!stop.stop_requested()) {
        HANDLE file = CreateFileW(path.c_str(), GENERIC_READ,
            FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr,
            OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
        if (file != INVALID_HANDLE_VALUE) {
            constexpr DWORD header = offsetof(padlcd_frame, rgb);
            DWORD count;
            if (ReadFile(file, frame.get(), header, &count, nullptr)
                && count == header && frame->magic == PADLCD_FRAME_MAGIC && frame->sequence != last
                && ReadFile(file, frame->rgb, PADLCD_FRAME_BYTES, &count, nullptr)
                && count == PADLCD_FRAME_BYTES) {
                std::lock_guard lock(frameMutex);
                std::copy_n(frame->rgb, pixels.size(), pixels.begin());
                last = frame->sequence;
                ++frameId;
                frameArrived = true;
            }
            CloseHandle(file);
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(15));
    }
}

void testPattern()
{
    for (int y = 0; y < PADLCD_FRAME_HEIGHT; ++y)
        for (int x = 0; x < PADLCD_FRAME_WIDTH; ++x) {
            const auto offset = (y * PADLCD_FRAME_WIDTH + x) * 3;
            pixels[offset] = x * 255 / (PADLCD_FRAME_WIDTH - 1);
            pixels[offset + 1] = y * 255 / (PADLCD_FRAME_HEIGHT - 1);
            pixels[offset + 2] = x % 64 < 3 || y % 64 < 3 ? 255 : 0;
        }
}

DisplayFrame MSGPIAPI renderFrame(void*)
{
    // VPX consumes this snapshot on the calling thread. The reader never
    // writes to it and the next call on that thread only copies new frames.
    thread_local Pixels snapshot;
    thread_local unsigned int snapshotId = 0;
    const char* notice = nullptr;
    {
        std::lock_guard lock(frameMutex);
        if (snapshotId != frameId) {
            snapshot = pixels;
            snapshotId = frameId;
        }
        if (frameArrived && !announced) {
            announced = true;
            notice = pattern ? "Rendering Stern LCD test pattern" : "Rendering live Stern LCD frames";
        }
    }
    if (notice && logging && logging->version == 1)
        logging->Log("Spike2LCD", __func__, __LINE__, LPI_LVL_INFO, notice);
    return {snapshotId, snapshot.data()};
}

void MSGPIAPI describeDisplay(unsigned int, void*, void* data)
{
    if (!active)
        return;
    auto& request = *static_cast<GetDisplaySrcMsg*>(data);
    const unsigned int slot = request.count++;
    if (slot >= request.maxEntryCount)
        return;
    DisplaySrcId display{};
    display.id.endpointId = endpoint;
    display.width = PADLCD_FRAME_WIDTH;
    display.height = PADLCD_FRAME_HEIGHT;
    display.hardware = CTLPI_DISPLAY_HARDWARE_LCD_DISPLAY;
    display.frameFormat = CTLPI_DISPLAY_FORMAT_SRGB888;
    display.GetRenderFrame = renderFrame;
    request.entries[slot] = display;
}

void MSGPIAPI start(unsigned int, void*, void*)
{
    if (active)
        return;
    const auto path = framePath();
    if (path.empty())
        return;
    {
        std::lock_guard lock(frameMutex);
        pixels.fill(0);
        pattern = path == L"test";
        frameArrived = pattern;
        announced = false;
        if (pattern)
            testPattern();
        ++frameId;
    }
    if (path != L"test")
        reader = std::jthread(readFrames, path);
    active = true;
    messages->BroadcastMsg(endpoint, displaysChanged, nullptr);
}

void MSGPIAPI stop(unsigned int, void*, void*)
{
    if (!active)
        return;
    active = false;
    messages->BroadcastMsg(endpoint, displaysChanged, nullptr);
    if (reader.joinable()) {
        reader.request_stop();
        reader.join();
    }
}
}

MSGPI_EXPORT void MSGPIAPI Spike2LCDPluginLoad(uint32_t id, const MsgPluginAPI* api)
{
    if (api->version != 1)
        return;
    messages = api;
    endpoint = id;
    const auto logApi = api->GetMsgID(LOGPI_NAMESPACE, LOGPI_MSG_GET_API);
    api->BroadcastMsg(id, logApi, &logging);
    api->ReleaseMsgID(logApi);
    getDisplays = api->GetMsgID(CTLPI_NAMESPACE, CTLPI_DISPLAY_GET_SRC_MSG);
    displaysChanged = api->GetMsgID(CTLPI_NAMESPACE, CTLPI_DISPLAY_ON_SRC_CHG_MSG);
    gameStart = api->GetMsgID(vpxNamespace, "OnGameStart:1");
    gameEnd = api->GetMsgID(vpxNamespace, "OnGameEnd:1");
    api->SubscribeMsg(id, getDisplays, describeDisplay, nullptr);
    api->SubscribeMsg(id, gameStart, start, nullptr);
    api->SubscribeMsg(id, gameEnd, stop, nullptr);
}

MSGPI_EXPORT void MSGPIAPI Spike2LCDPluginUnload()
{
    if (!messages)
        return;
    stop(0, nullptr, nullptr);
    messages->UnsubscribeMsg(getDisplays, describeDisplay, nullptr);
    messages->UnsubscribeMsg(gameStart, start, nullptr);
    messages->UnsubscribeMsg(gameEnd, stop, nullptr);
    for (auto id : {getDisplays, displaysChanged, gameStart, gameEnd})
        messages->ReleaseMsgID(id);
    messages = nullptr;
    logging = nullptr;
}
