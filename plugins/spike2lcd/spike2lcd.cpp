#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <cwchar>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <unordered_map>
#include <vector>
#include <winsock2.h>
#include <ws2tcpip.h>
#include <Windows.h>

#include "ControllerPlugin.h"
#include "LoggingPlugin.h"
#include "padlcdframe.h"

static_assert(PADLCD_FRAME_HEADER_BYTES == 16, "Unexpected padlcd_frame header layout");

namespace {
constexpr char vpxNamespace[] = "VPX";
using Pixels = std::array<unsigned char, PADLCD_FRAME_BYTES>;
constexpr auto filePollInterval = std::chrono::milliseconds(15);
constexpr long filePollMicros = std::chrono::duration_cast<std::chrono::microseconds>(filePollInterval).count();

struct ThreadSnapshot {
    std::shared_ptr<const padlcd_frame> frame;
    unsigned int id = 0;
};

const Pixels emptyFrame{};
const MsgPluginAPI* messages;
const LoggingPluginAPI* logging;
uint32_t endpoint;
unsigned int getDisplays, displaysChanged, gameStart, gameEnd;
std::atomic_bool active;
std::jthread reader;
std::mutex frameMutex;
std::shared_ptr<padlcd_frame> currentFrame;
std::unordered_map<DWORD, ThreadSnapshot> threadSnapshots;
unsigned int frameId;
bool frameArrived, announced, pattern;

void logInfo(const char* message)
{
    if (message && logging && logging->version == 1)
        logging->Log("Spike2LCD", __func__, __LINE__, LPI_LVL_INFO, message);
}

std::wstring envVar(const wchar_t* name)
{
    const DWORD capacity = GetEnvironmentVariableW(name, nullptr, 0);
    if (capacity == 0)
        return {};
    std::wstring value(capacity, L'\0');
    const DWORD length = GetEnvironmentVariableW(name, value.data(), capacity);
    if (length == 0 || length >= capacity)
        return {};
    value.resize(length);
    return value;
}

std::wstring framePath()
{
    auto path = envVar(L"PAD_NATIVE_LCD");
    if (!path.empty())
        return path;
    const auto local = envVar(L"LOCALAPPDATA");
    return local.empty() ? std::wstring() : local + L"\\Spike2Vpx\\native\\direct-lcd.rgb";
}

bool tcpTransportAllowed()
{
    const auto mode = envVar(L"PAD_NATIVE_LCD_TRANSPORT");
    return mode.empty() || _wcsicmp(mode.c_str(), L"file") != 0;
}

uint16_t parsePortText(const char* text, size_t length)
{
    size_t i = 0;
    while (i < length && (text[i] == ' ' || text[i] == '\t' || text[i] == '\r' || text[i] == '\n'))
        ++i;
    if (i == length || text[i] < '0' || text[i] > '9')
        return 0;
    unsigned int value = 0;
    while (i < length && text[i] >= '0' && text[i] <= '9') {
        value = value * 10 + static_cast<unsigned int>(text[i] - '0');
        if (value > 65535)
            return 0;
        ++i;
    }
    while (i < length && (text[i] == ' ' || text[i] == '\t' || text[i] == '\r' || text[i] == '\n'))
        ++i;
    return (i == length && value > 0) ? static_cast<uint16_t>(value) : 0;
}

uint16_t readPortFile(const std::wstring& path)
{
    HANDLE file = CreateFileW(path.c_str(), GENERIC_READ,
        FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr,
        OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file == INVALID_HANDLE_VALUE)
        return 0;
    char buffer[32]{};
    DWORD count = 0;
    const BOOL ok = ReadFile(file, buffer, sizeof(buffer) - 1, &count, nullptr);
    CloseHandle(file);
    return ok && count > 0 ? parsePortText(buffer, count) : 0;
}

struct WinsockGuard {
    bool ready = false;
    explicit WinsockGuard(bool enabled)
    {
        WSADATA data{};
        ready = enabled && WSAStartup(MAKEWORD(2, 2), &data) == 0;
    }
    ~WinsockGuard()
    {
        if (ready)
            WSACleanup();
    }
};

struct FramePool {
    std::vector<std::shared_ptr<padlcd_frame>> buffers;

    std::shared_ptr<padlcd_frame> acquire()
    {
        for (auto& buf : buffers) {
            if (buf && buf.use_count() == 1)
                return buf;
        }
        auto fresh = std::make_shared<padlcd_frame>();
        buffers.push_back(fresh);
        return fresh;
    }
};

struct FileFrames {
    const std::wstring& path;
    uint64_t& last;
    FramePool& pool;
    std::chrono::steady_clock::time_point nextPoll = std::chrono::steady_clock::time_point::min();

    void poll();
};

SOCKET connectLoopback(uint16_t port, FileFrames& file, std::stop_token stop)
{
    SOCKET sock = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (sock == INVALID_SOCKET)
        return INVALID_SOCKET;

    u_long nonblock = 1;
    if (ioctlsocket(sock, FIONBIO, &nonblock) != 0) {
        closesocket(sock);
        return INVALID_SOCKET;
    }

    sockaddr_in addr{};
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    addr.sin_port = htons(port);

    int rc = connect(sock, reinterpret_cast<const sockaddr*>(&addr), sizeof(addr));
    if (rc == SOCKET_ERROR) {
        if (WSAGetLastError() != WSAEWOULDBLOCK) {
            closesocket(sock);
            return INVALID_SOCKET;
        }
        const auto deadline = std::chrono::steady_clock::now() + std::chrono::milliseconds(500);
        bool connected = false;
        while (!stop.stop_requested() && std::chrono::steady_clock::now() < deadline) {
            file.poll();
            fd_set wfds, efds;
            FD_ZERO(&wfds);
            FD_ZERO(&efds);
            FD_SET(sock, &wfds);
            FD_SET(sock, &efds);
            timeval tv{0, filePollMicros};
            rc = select(0, nullptr, &wfds, &efds, &tv);
            if (rc < 0 || FD_ISSET(sock, &efds))
                break;
            if (rc > 0 && FD_ISSET(sock, &wfds)) {
                int soError = 0;
                int len = sizeof(soError);
                if (getsockopt(sock, SOL_SOCKET, SO_ERROR, reinterpret_cast<char*>(&soError), &len) == 0
                    && soError == 0)
                    connected = true;
                break;
            }
        }
        if (!connected) {
            closesocket(sock);
            return INVALID_SOCKET;
        }
    }

    int one = 1;
    int rcvbuf = 1024 * 1024;
    setsockopt(sock, IPPROTO_TCP, TCP_NODELAY, reinterpret_cast<const char*>(&one), sizeof(one));
    setsockopt(sock, SOL_SOCKET, SO_RCVBUF, reinterpret_cast<const char*>(&rcvbuf), sizeof(rcvbuf));
    return sock;
}

bool recvFrame(SOCKET sock, padlcd_frame& frame, FileFrames& file, bool receivedFrame, std::stop_token stop)
{
    auto* out = reinterpret_cast<char*>(&frame);
    constexpr size_t bytes = PADLCD_FRAME_PACKET_BYTES;
    const auto start = std::chrono::steady_clock::now();
    const auto deadline = start + std::chrono::seconds(1);
    const auto grace = std::chrono::milliseconds(100);
    // Give an established stream time to deliver its next frame before checking the share.
    const auto fallbackAfter = receivedFrame ? start + grace : start;
    size_t received = 0;
    while (received < bytes && !stop.stop_requested()) {
        const auto now = std::chrono::steady_clock::now();
        if (now >= deadline)
            break;
        const bool useFile = now >= fallbackAfter;
        if (useFile)
            file.poll();
        const int n = recv(sock, out + received, static_cast<int>(bytes - received), 0);
        if (n > 0) {
            received += static_cast<size_t>(n);
            continue;
        }
        if (n == 0)
            return false;
        if (WSAGetLastError() != WSAEWOULDBLOCK)
            return false;
        fd_set rfds;
        FD_ZERO(&rfds);
        FD_SET(sock, &rfds);
        timeval tv{0, useFile ? filePollMicros : static_cast<long>(
            std::chrono::duration_cast<std::chrono::microseconds>(fallbackAfter - now).count())};
        if (select(0, &rfds, nullptr, nullptr, &tv) < 0)
            return false;
    }
    return received == bytes && frame.magic == PADLCD_FRAME_MAGIC;
}

void publishFrame(std::shared_ptr<padlcd_frame> frame, uint64_t& last)
{
    // Both transports use the renderer's monotonic capture timestamp.
    if (frame->sequence <= last)
        return;
    last = frame->sequence;
    std::lock_guard lock(frameMutex);
    // Publishing only swaps a shared_ptr, so render threads keep their
    // snapshots intact without copying 691 KB under the render lock.
    currentFrame = std::move(frame);
    ++frameId;
    frameArrived = true;
}

void streamTcpFrames(SOCKET sock, FramePool& pool, FileFrames& file,
                     bool& tcpAnnounced, std::stop_token stop)
{
    bool receivedFrame = false;
    while (!stop.stop_requested()) {
        auto frame = pool.acquire();
        if (!recvFrame(sock, *frame, file, receivedFrame, stop))
            break;
        receivedFrame = true;
        if (!tcpAnnounced) {
            logInfo("Streaming live Stern LCD frames over loopback TCP");
            tcpAnnounced = true;
        }
        publishFrame(std::move(frame), file.last);
    }
}

void FileFrames::poll()
{
    const auto now = std::chrono::steady_clock::now();
    if (now < nextPoll)
        return;
    nextPoll = now + filePollInterval;
    HANDLE file = CreateFileW(path.c_str(), GENERIC_READ,
        FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr,
        OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file == INVALID_HANDLE_VALUE)
        return;
    auto frame = pool.acquire();
    constexpr DWORD header = static_cast<DWORD>(PADLCD_FRAME_HEADER_BYTES);
    DWORD count = 0;
    if (ReadFile(file, frame.get(), header, &count, nullptr)
        && count == header && frame->magic == PADLCD_FRAME_MAGIC && frame->sequence > last
        && ReadFile(file, frame->rgb, PADLCD_FRAME_BYTES, &count, nullptr)
        && count == PADLCD_FRAME_BYTES) {
        publishFrame(std::move(frame), last);
    }
    CloseHandle(file);
}

void readFrames(std::stop_token stop, const std::wstring& path)
{
    uint64_t last = 0;
    FramePool pool;
    FileFrames file{path, last, pool};
    const std::wstring portPath = path + L".port";
    WinsockGuard winsock(tcpTransportAllowed());
    bool tcpAnnounced = false;
    uint16_t lastPort = 0;
    auto nextPortCheck = std::chrono::steady_clock::time_point::min();
    auto nextTcpAttempt = std::chrono::steady_clock::time_point::min();

    while (!stop.stop_requested()) {
        const auto now = std::chrono::steady_clock::now();
        if (winsock.ready && now >= nextPortCheck) {
            nextPortCheck = now + std::chrono::milliseconds(250);
            const uint16_t port = readPortFile(portPath);
            if (port != 0 && (port != lastPort || now >= nextTcpAttempt)) {
                SOCKET sock = connectLoopback(port, file, stop);
                if (sock != INVALID_SOCKET) {
                    streamTcpFrames(sock, pool, file, tcpAnnounced, stop);
                    closesocket(sock);
                }
                // Forwarding can become available after the port file appears.
                nextTcpAttempt = std::chrono::steady_clock::now() + std::chrono::seconds(2);
            }
            lastPort = port;
        }
        if (stop.stop_requested())
            break;
        file.poll();
        std::this_thread::sleep_for(filePollInterval);
    }
}

void testPattern(padlcd_frame& frame)
{
    for (int y = 0; y < PADLCD_FRAME_HEIGHT; ++y)
        for (int x = 0; x < PADLCD_FRAME_WIDTH; ++x) {
            const auto offset = (y * PADLCD_FRAME_WIDTH + x) * 3;
            frame.rgb[offset] = x * 255 / (PADLCD_FRAME_WIDTH - 1);
            frame.rgb[offset + 1] = y * 255 / (PADLCD_FRAME_HEIGHT - 1);
            frame.rgb[offset + 2] = x % 64 < 3 || y % 64 < 3 ? 255 : 0;
        }
}

DisplayFrame MSGPIAPI renderFrame(void*)
{
    // VPX consumes this snapshot on the calling thread. Holding a per-thread
    // shared_ptr avoids a 691 KB copy on VPX's render thread while keeping
    // each thread's previous snapshot immutable and FreeLibrary-safe.
    const DWORD tid = GetCurrentThreadId();
    const unsigned char* rgb = emptyFrame.data();
    unsigned int snapshotId = 0;
    const char* notice = nullptr;
    {
        std::lock_guard lock(frameMutex);
        auto& slot = threadSnapshots[tid];
        if (currentFrame && slot.id != frameId) {
            slot.frame = currentFrame;
            slot.id = frameId;
        }
        if (slot.frame) {
            rgb = slot.frame->rgb;
            snapshotId = slot.id;
        }
        if (frameArrived && !announced) {
            announced = true;
            notice = pattern ? "Rendering Stern LCD test pattern" : "Rendering live Stern LCD frames";
        }
    }
    if (notice && logging && logging->version == 1)
        logging->Log("Spike2LCD", __func__, __LINE__, LPI_LVL_INFO, notice);
    return {snapshotId, rgb};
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
        threadSnapshots.clear();
        currentFrame = std::make_shared<padlcd_frame>();
        pattern = path == L"test";
        frameArrived = pattern;
        announced = false;
        if (pattern)
            testPattern(*currentFrame);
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
    std::lock_guard lock(frameMutex);
    threadSnapshots.clear();
    currentFrame.reset();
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
