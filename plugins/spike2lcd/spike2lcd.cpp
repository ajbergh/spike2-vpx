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
    return envVar(L"PAD_NATIVE_LCD");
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
    WinsockGuard()
    {
        WSADATA data{};
        ready = WSAStartup(MAKEWORD(2, 2), &data) == 0;
    }
    ~WinsockGuard()
    {
        if (ready)
            WSACleanup();
    }
};

SOCKET connectLoopback(uint16_t port, std::stop_token stop)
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
            fd_set wfds, efds;
            FD_ZERO(&wfds);
            FD_ZERO(&efds);
            FD_SET(sock, &wfds);
            FD_SET(sock, &efds);
            timeval tv{0, 50000};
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
    setsockopt(sock, IPPROTO_TCP, TCP_NODELAY, reinterpret_cast<const char*>(&one), sizeof(one));
    return sock;
}

bool recvExact(SOCKET sock, void* destination, size_t bytes, std::stop_token stop)
{
    auto* out = static_cast<char*>(destination);
    size_t received = 0;
    while (received < bytes && !stop.stop_requested()) {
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
        timeval tv{0, 100000};
        if (select(0, &rfds, nullptr, nullptr, &tv) < 0)
            return false;
    }
    return received == bytes;
}

void publishFrame(const padlcd_frame& frame, uint64_t& last)
{
    if (frame.magic != PADLCD_FRAME_MAGIC || frame.sequence == last)
        return;
    std::lock_guard lock(frameMutex);
    std::copy_n(frame.rgb, pixels.size(), pixels.begin());
    last = frame.sequence;
    ++frameId;
    frameArrived = true;
}

void streamTcpFrames(SOCKET sock, padlcd_frame& frame, uint64_t& last, std::stop_token stop)
{
    while (!stop.stop_requested()) {
        if (!recvExact(sock, &frame, PADLCD_FRAME_PACKET_BYTES, stop))
            break;
        if (frame.magic != PADLCD_FRAME_MAGIC)
            break;
        publishFrame(frame, last);
    }
}

void readFrameFile(const std::wstring& path, padlcd_frame& frame, uint64_t& last)
{
    HANDLE file = CreateFileW(path.c_str(), GENERIC_READ,
        FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, nullptr,
        OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file == INVALID_HANDLE_VALUE)
        return;
    constexpr DWORD header = static_cast<DWORD>(PADLCD_FRAME_HEADER_BYTES);
    DWORD count = 0;
    if (ReadFile(file, &frame, header, &count, nullptr)
        && count == header && frame.magic == PADLCD_FRAME_MAGIC && frame.sequence != last
        && ReadFile(file, frame.rgb, PADLCD_FRAME_BYTES, &count, nullptr)
        && count == PADLCD_FRAME_BYTES) {
        publishFrame(frame, last);
    }
    CloseHandle(file);
}

void readFrames(std::stop_token stop, const std::wstring& path)
{
    auto frame = std::make_unique<padlcd_frame>();
    uint64_t last = 0;
    const std::wstring portPath = path + L".port";
    const bool allowTcp = tcpTransportAllowed();
    WinsockGuard winsock;
    uint16_t failedPort = 0;
    int portFailures = 0;
    auto nextTcpAttempt = std::chrono::steady_clock::time_point::min();

    while (!stop.stop_requested()) {
        if (allowTcp && winsock.ready) {
            const uint16_t port = readPortFile(portPath);
            if (port != 0) {
                if (port != failedPort) {
                    failedPort = 0;
                    portFailures = 0;
                    nextTcpAttempt = std::chrono::steady_clock::time_point::min();
                }
                const auto now = std::chrono::steady_clock::now();
                if (portFailures < 2 && now >= nextTcpAttempt) {
                    SOCKET sock = connectLoopback(port, stop);
                    if (sock != INVALID_SOCKET) {
                        failedPort = 0;
                        portFailures = 0;
                        logInfo("Streaming live Stern LCD frames over loopback TCP");
                        streamTcpFrames(sock, *frame, last, stop);
                        closesocket(sock);
                        if (!stop.stop_requested()) {
                            nextTcpAttempt = std::chrono::steady_clock::now() + std::chrono::milliseconds(50);
                            std::this_thread::sleep_for(std::chrono::milliseconds(15));
                        }
                        continue;
                    }
                    failedPort = port;
                    ++portFailures;
                    nextTcpAttempt = std::chrono::steady_clock::now() + std::chrono::milliseconds(250);
                }
            }
        }
        readFrameFile(path, *frame, last);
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
