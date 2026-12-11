// SPIKE 2 plugin for Visual Pinball X 10.9 (Linux): Spike2Vpx.Controller.
//
// On Windows, Spike2Vpx.Controller is a Python COM server
// (tools/spike2_emu/vpx/padcontroller.py). VPX 10.9 lets a plugin answer a
// script's CreateObject instead: SetCOMObjectOverride rewrites
// CreateObject("Spike2Vpx.Controller") in the table script and in every .vbs
// it loads through GetTextFile (PADSPIKE2.vbs, core.vbs) into an object of
// the class below. Patched tables therefore run unchanged.
//
// THE SIDECAR. On Windows every table call is a COM round trip into
// padcontroller.py's Bridge. Here every call is the same round trip over a
// socket into tools/spike2_emu/vpx/padsidecar.py, which owns a Bridge: the
// map, the lamp and coil decoding, the switch holder, starting the run with
// watch.sh and stopping it. One Bridge, both systems. padsidecar.py's
// docstring has the protocol.
//
// Where the rig is: [Plugin.Spike2] RigFolder (tools/spike2_emu), else
// $SPIKE2_VPX_RIG, else the checkout this library was built in.
//
// WHY EVERY MEMBER, and not just the interesting ones: the COM server was
// dynamic (padcontroller.py's _Anything answers anything with 0), while this
// API is statically typed. A member missing here is a VBScript runtime
// error in the table, not a quiet 0. The list was taken from what
// PADSPIKE2.vbs, VPX's core.vbs and the Godzilla patcher's output call.

#include "MsgPlugin.h"
#include "ControllerPlugin.h"
#include "LoggingPlugin.h"
#include "ScriptablePlugin.h"
#include "VPXPlugin.h"
#include "padlcdframe.h"     // tools/spike2_emu: the frames padglhost publishes

#include <array>
#include <atomic>
#include <cerrno>
#include <climits>
#include <csignal>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <set>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#include <dlfcn.h>
#include <poll.h>
#include <fcntl.h>
#include <spawn.h>
#include <sys/inotify.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

extern char** environ;

using std::string;
using namespace std::string_literals;

namespace Spike2 {

LPI_USE_CPP();
#define LOGI LPI_LOGI_CPP
#define LOGW LPI_LOGW_CPP
#define LOGE LPI_LOGE_CPP

PSC_USE_ERROR();

// What core.vbs compares Controller.Version with; padcontroller.py's VERSION.
constexpr const char* kVersion = "03060000";

// VPX's own folders (VPXInfo), for the sidecar's DOF: libdof.so ships in
// <path>/plugins/dof, and VPX's DOF plugin reads its config from prefPath
static string vpxPath, vpxPrefPath;

MSGPI_FOLDER_VAL_SETTING(rigFolderProp, "RigFolder", "SPIKE 2 rig folder",
   "The rig's tools/spike2_emu folder (watch.sh, vpx/padsidecar.py)", true, "", 1024);
MSGPI_STRING_VAL_SETTING(pythonProp, "Python", "Python", "The Python 3 that runs padsidecar.py", true, "python3", 256);
MSGPI_BOOL_VAL_SETTING(showGameWindowProp, "ShowGameWindow", "Show the game's own window",
   "Also show the emulator's own LCD window on the desktop (VPX shows the LCD either way)", true, false);

static bool IsFile(const string& path)
{
   struct stat st;
   return stat(path.c_str(), &st) == 0 && S_ISREG(st.st_mode);
}

// tools/spike2_emu: the setting, the environment, else beside this library in
// the checkout it was built in (plugins/spike2/build/spike2/plugin-spike2.so).
static string RigFolder()
{
   const string sidecar = "/vpx/padsidecar.py";
   if (rigFolderProp_Val[0] != '\0')
      return rigFolderProp_Val;
   if (const char* env = getenv("SPIKE2_VPX_RIG"); env && *env)
      return env;
   Dl_info info;
   char real[PATH_MAX];
   if (dladdr(reinterpret_cast<void*>(&RigFolder), &info) && info.dli_fname && realpath(info.dli_fname, real))
   {
      string dir = real;
      for (int up = 0; up < 6 && dir.size() > 1; up++)
      {
         dir = dir.substr(0, dir.find_last_of('/'));
         if (IsFile(dir + "/tools/spike2_emu" + sidecar))
            return dir + "/tools/spike2_emu";
      }
   }
   return {};
}

///////////////////////////////////////////////////////////////////////////////
// The LCD, as a VPX display source (milestone 6).
//
// padglhost publishes the game's screen as PADRGB1 frames (padlcdframe.h,
// 640x360 sRGB) when PAD_NATIVE_LCD names a file: written beside it and
// renamed over it, one rename per frame. The controller picks the file (in
// /dev/shm, per user) and hands it to the run through the sidecar's
// environment; a thread here wakes on each rename (inotify) and keeps the
// latest frame. VPX asks for it on its render thread. The display is
// LCD-type 16:9, which VPX's Nixie plugin draws in the ScoreView window with
// its stock layout (lay16x9-lcd.nix), and a table flasher can show through
// ctrl://spike2/display.
//
// The Windows plugin (plugins/spike2lcd) reads the same frames over TCP from
// WSL; on Linux the file in shared memory is the cheaper path.

static_assert(PADLCD_FRAME_HEADER_BYTES == 16, "Unexpected padlcd_frame header layout");

class LcdSource
{
public:
   static string FramePath()
   {
      return "/dev/shm/spike2-vpx-"s + std::to_string(getuid()) + "/lcd.rgb"s;
   }

   void Start()
   {
      if (m_active)
         return;
      const string path = FramePath();
      const string dir = path.substr(0, path.find_last_of('/'));
      mkdir(dir.c_str(), 0700);
      unlink(path.c_str());             // an old run's last frame is not this run's
      {
         std::lock_guard lock(m_mutex);
         std::fill(m_pixels.begin(), m_pixels.end(), 0);
         m_frameId++;
         m_last = 0;
      }
      m_stop = false;
      m_reader = std::thread([this, dir, path]() { Read(dir, path); });
      m_active = true;
   }

   void Stop()
   {
      if (!m_active)
         return;
      m_active = false;
      m_stop = true;
      if (m_reader.joinable())
         m_reader.join();
   }

   bool Active() const { return m_active; }
   unsigned int Frames() const { return m_frames; }

   // VPX's render thread: a snapshot only it touches, refreshed when a new
   // frame came (the Windows plugin's scheme)
   DisplayFrame RenderFrame()
   {
      thread_local std::vector<unsigned char> snapshot(PADLCD_FRAME_BYTES);
      thread_local unsigned int snapshotId = 0;
      std::lock_guard lock(m_mutex);
      if (snapshotId != m_frameId)
      {
         std::copy(m_pixels.begin(), m_pixels.end(), snapshot.begin());
         snapshotId = m_frameId;
      }
      return { snapshotId, snapshot.data() };
   }

private:
   void Read(const string& dir, const string& path)
   {
      const string name = path.substr(path.find_last_of('/') + 1);
      auto frame = std::make_unique<padlcd_frame>();
      const int in = inotify_init1(IN_CLOEXEC | IN_NONBLOCK);
      if (in >= 0)
         inotify_add_watch(in, dir.c_str(), IN_MOVED_TO | IN_CLOSE_WRITE);
      while (!m_stop)
      {
         // a rename of our file, or 100 ms (no inotify, or a missed event)
         bool fresh = in < 0;
         if (in >= 0)
         {
            pollfd p { in, POLLIN, 0 };
            if (poll(&p, 1, 100) > 0)
            {
               alignas(inotify_event) char buf[4096];
               ssize_t n;
               while ((n = read(in, buf, sizeof(buf))) > 0)
                  for (char* e = buf; e < buf + n; e += sizeof(inotify_event) + reinterpret_cast<inotify_event*>(e)->len)
                  {
                     const auto* ev = reinterpret_cast<inotify_event*>(e);
                     if (ev->len && name == ev->name)
                        fresh = true;
                  }
            }
            else
               fresh = true;             // the timeout: look anyway
         }
         else
            usleep(15000);
         if (fresh)
            Load(path, *frame);
      }
      if (in >= 0)
         close(in);
   }

   void Load(const string& path, padlcd_frame& frame)
   {
      const int fd = open(path.c_str(), O_RDONLY | O_CLOEXEC);
      if (fd < 0)
         return;
      size_t got = 0;
      char* out = reinterpret_cast<char*>(&frame);
      while (got < PADLCD_FRAME_PACKET_BYTES)
      {
         const ssize_t n = read(fd, out + got, PADLCD_FRAME_PACKET_BYTES - got);
         if (n <= 0)
            break;
         got += static_cast<size_t>(n);
      }
      close(fd);
      if (got != PADLCD_FRAME_PACKET_BYTES || frame.magic != PADLCD_FRAME_MAGIC || frame.sequence <= m_last)
         return;
      std::lock_guard lock(m_mutex);
      std::copy(frame.rgb, frame.rgb + PADLCD_FRAME_BYTES, m_pixels.begin());
      m_last = frame.sequence;
      m_frameId++;
      m_frames++;
   }

   std::mutex m_mutex;
   std::vector<unsigned char> m_pixels = std::vector<unsigned char>(PADLCD_FRAME_BYTES);
   unsigned int m_frameId = 0;
   uint64_t m_last = 0;
   std::atomic<unsigned int> m_frames { 0 };
   std::atomic<bool> m_active { false }, m_stop { false };
   std::thread m_reader;
};

static LcdSource lcd;

///////////////////////////////////////////////////////////////////////////////
// The sidecar: padsidecar.py on a socket pair. A request is one line; Ask
// waits for its one-line reply. A sidecar that dies or stops answering is
// dropped (killed if need be), and the controller then answers as if nothing
// happens, so the table keeps running.

class Sidecar
{
public:
   ~Sidecar() { Close(); }

   bool Start()
   {
      const string rig = RigFolder();
      const string script = rig + "/vpx/padsidecar.py";
      if (rig.empty() || !IsFile(script))
      {
         LOGE("padsidecar.py not found (rig folder '"s + rig + "'): set [Plugin.Spike2] RigFolder to tools/spike2_emu"s);
         return false;
      }
      int sv[2];
      if (socketpair(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0, sv) != 0)
      {
         LOGE("socketpair failed: "s + strerror(errno));
         return false;
      }
      posix_spawn_file_actions_t fa;
      posix_spawn_file_actions_init(&fa);
      posix_spawn_file_actions_adddup2(&fa, sv[1], 0);
      posix_spawn_file_actions_adddup2(&fa, sv[1], 1);
      posix_spawnattr_t attr;
      posix_spawnattr_init(&attr);
      // a child that starts with SIGPIPE ignored or signals blocked by VPX's
      // threads behaves oddly: give it the defaults
      sigset_t none, all;
      sigemptyset(&none);
      sigfillset(&all);
      posix_spawnattr_setsigmask(&attr, &none);
      posix_spawnattr_setsigdefault(&attr, &all);
      // its own process group: Ctrl-C in VPX's terminal is VPX's, and the
      // sidecar stops the run when we close the socket
      posix_spawnattr_setpgroup(&attr, 0);
      posix_spawnattr_setflags(&attr, POSIX_SPAWN_SETSIGMASK | POSIX_SPAWN_SETSIGDEF | POSIX_SPAWN_SETPGROUP);
      const string python = pythonProp_Val[0] ? pythonProp_Val : "python3";
      std::vector<char*> argv { const_cast<char*>(python.c_str()), const_cast<char*>("-u"), const_cast<char*>(script.c_str()), nullptr };
      // The run the sidecar starts publishes the LCD for us (LcdSource) and
      // keeps its own window off the desktop: VPX shows the LCD
      std::vector<string> env;
      for (char** e = environ; *e; e++)
      {
         const string kv = *e;
         if (kv.rfind("PAD_NATIVE_LCD", 0) != 0 && kv.rfind("PAD_GL_WINDOW_UNMAPPED=", 0) != 0)
            env.push_back(kv);
      }
      env.push_back("PAD_NATIVE_LCD="s + LcdSource::FramePath());
      env.push_back("PAD_NATIVE_LCD_TRANSPORT=file"s);
      env.push_back("PAD_NATIVE_LCD_FPS=60"s);
      if (!showGameWindowProp_Val)
         env.push_back("PAD_GL_WINDOW_UNMAPPED=1"s);
      if (!vpxPath.empty())
         env.push_back("PAD_VPX_DIR="s + vpxPath);
      if (!vpxPrefPath.empty())
         env.push_back("PAD_VPX_PREF="s + vpxPrefPath);
      std::vector<char*> envp;
      for (auto& kv : env)
         envp.push_back(kv.data());
      envp.push_back(nullptr);
      const int rc = posix_spawnp(&m_pid, python.c_str(), &fa, &attr, argv.data(), envp.data());
      posix_spawn_file_actions_destroy(&fa);
      posix_spawnattr_destroy(&attr);
      close(sv[1]);
      if (rc != 0)
      {
         close(sv[0]);
         m_pid = 0;
         LOGE("could not start "s + python + " "s + script + ": "s + strerror(rc));
         return false;
      }
      m_fd = sv[0];
      LOGI("sidecar started: "s + python + " "s + script + " (pid "s + std::to_string(m_pid) + ")"s);
      return true;
   }

   bool Up() const { return m_fd >= 0; }

   void Tell(const string& line)
   {
      if (m_fd < 0)
         return;
      const string out = line + "\n";
      size_t done = 0;
      while (done < out.size())
      {
         const ssize_t n = send(m_fd, out.data() + done, out.size() - done, MSG_NOSIGNAL);
         if (n < 0 && errno == EINTR)
            continue;
         if (n <= 0)
         {
            Lost("write failed: "s + strerror(errno));
            return;
         }
         done += static_cast<size_t>(n);
      }
   }

   // The reply line, or `fallback` when the sidecar is gone or too slow.
   string Ask(const string& line, int timeoutMs = 5000, const string& fallback = {})
   {
      Tell(line);
      while (m_fd >= 0)
      {
         if (const size_t eol = m_buf.find('\n'); eol != string::npos)
         {
            string reply = m_buf.substr(0, eol);
            m_buf.erase(0, eol + 1);
            return reply;
         }
         pollfd p { m_fd, POLLIN, 0 };
         const int r = poll(&p, 1, timeoutMs);
         if (r < 0 && errno == EINTR)
            continue;
         if (r == 0)
         {
            Lost("no reply to '"s + line + "' in "s + std::to_string(timeoutMs) + " ms"s);
            break;
         }
         char chunk[4096];
         const ssize_t n = recv(m_fd, chunk, sizeof(chunk), 0);
         if (n < 0 && errno == EINTR)
            continue;
         if (n <= 0)
         {
            Lost("the sidecar closed its end"s);
            break;
         }
         m_buf.append(chunk, static_cast<size_t>(n));
      }
      return fallback;
   }

   // EOF tells the sidecar to stop what it started; then it exits.
   void Close(int waitMs = 20000)
   {
      if (m_fd >= 0)
      {
         shutdown(m_fd, SHUT_WR);
         close(m_fd);
         m_fd = -1;
      }
      if (m_pid > 0)
      {
         int status;
         for (int waited = 0; waited < waitMs; waited += 50)
         {
            if (waitpid(m_pid, &status, WNOHANG) == m_pid)
            {
               m_pid = 0;
               return;
            }
            usleep(50000);
         }
         LOGW("sidecar did not exit; killing it"s);
         kill(m_pid, SIGKILL);
         waitpid(m_pid, &status, 0);
         m_pid = 0;
      }
   }

private:
   void Lost(const string& why)
   {
      LOGE("sidecar lost: "s + why + ". The table runs on without the game."s);
      if (m_fd >= 0)
      {
         close(m_fd);
         m_fd = -1;
      }
      if (m_pid > 0)
      {
         kill(m_pid, SIGTERM);
         int status;
         for (int i = 0; i < 40 && waitpid(m_pid, &status, WNOHANG) != m_pid; i++)
            usleep(50000);
         if (waitpid(m_pid, &status, WNOHANG) == 0)
         {
            kill(m_pid, SIGKILL);
            waitpid(m_pid, &status, 0);
         }
         m_pid = 0;
      }
   }

   pid_t m_pid = 0;
   int m_fd = -1;
   string m_buf;
};

// "<n> <v> <n> <v> ..." as rows
static std::vector<std::array<int32_t, 2>> ParsePairs(const string& line)
{
   std::vector<std::array<int32_t, 2>> rows;
   const char* p = line.c_str();
   char* end;
   while (true)
   {
      const long n = strtol(p, &end, 10);
      if (end == p)
         break;
      p = end;
      const long v = strtol(p, &end, 10);
      if (end == p)
         break;
      p = end;
      rows.push_back({ static_cast<int32_t>(n), static_cast<int32_t>(v) });
   }
   return rows;
}

static int AskInt(Sidecar& sc, const string& line) { return atoi(sc.Ask(line, 5000, "0").c_str()); }

// One line, no newlines: what goes after a request word.
static string OneLine(string s)
{
   for (char& c : s)
      if (c == '\n' || c == '\r')
         c = ' ';
   return s;
}

// A tab-separated request, for text that may hold spaces (a table's path)
static string Fields(std::initializer_list<string> fields)
{
   string line;
   for (string f : fields)
   {
      for (char& c : f)
         if (c == '\t' || c == '\n' || c == '\r')
            c = ' ';
      line += (line.empty() ? "" : "\t") + f;
   }
   return line;
}

///////////////////////////////////////////////////////////////////////////////
// Arrays handed to the script. Rows of int32, as PinMAME's: ChangedLamps is
// an n x 2 array of (number, state), ChangedLEDs n x 3.

PSC_ARRAY2(Spike2_IntArray2D, int32, 0, 0)
PSC_ARRAY1(Spike2_ByteArray, uint8, 0)
PSC_ARRAY1(Spike2_IntArray, int32, 0)
// Arrays the script hands in: VPX converts a VBScript array into a plugin's
// array only for its plain integer types (int, not int32: DynamicScript.cpp),
// each element with VariantChangeType, so a Dictionary's "12" keys and
// True/False levels arrive as numbers. One that won't convert arrives as no
// array at all.
PSC_ARRAY1(Spike2_InArray, int, 0)
#define PSC_VAR_SET_Spike2_ByteArray(variant, value) PSC_VAR_SET_array1(Spike2_ByteArray, variant, value)
#define PSC_VAR_SET_Spike2_IntArray(variant, value) PSC_VAR_SET_array1(Spike2_IntArray, variant, value)

template <size_t N>
static ScriptArray* MakeRows(const std::vector<std::array<int32_t, N>>& rows)
{
   ScriptArray* array = static_cast<ScriptArray*>(malloc(sizeof(ScriptArray) + 2 * sizeof(unsigned int) + rows.size() * N * sizeof(int32_t)));
   array->Release = [](ScriptArray* me) { free(me); };
   array->lengths[0] = static_cast<unsigned int>(rows.size());
   array->lengths[1] = static_cast<unsigned int>(N);
   int32_t* p = reinterpret_cast<int32_t*>(&array->lengths[2]);
   for (const auto& r : rows)
      for (size_t i = 0; i < N; i++)
         *p++ = r[i];
   return array;
}

static std::vector<int> InArray(const ScriptVariant& v)
{
   if (v.vArray == nullptr)
      return {};
   const int* p = reinterpret_cast<const int*>(&v.vArray->lengths[1]);
   return std::vector<int>(p, p + v.vArray->lengths[0]);
}

// A rows-returning property. `args` are the extra arguments VBScript passes
// (ChangedLEDs takes masks); the stub accepts and ignores them.
#define S2_ROWS(name, cols, nargs, ...) \
   members.push_back({ { #name }, { "Spike2_IntArray2D" }, nargs, { __VA_ARGS__ }, \
      [](void* me, int, ScriptVariant* pArgs, ScriptVariant* pRet) { \
         pRet->vArray = MakeRows<cols>(static_cast<_BindedClass*>(me)->Get##name()); } });

///////////////////////////////////////////////////////////////////////////////
// Controller.Settings / Controller.Games(name).Settings: Value(name) as an
// int, remembered and otherwise ignored (core.vbs reads and writes "volume").

class Settings
{
   PSC_IMPLEMENT_REFCOUNT()
public:
   int GetValue(const string& name) const
   {
      const auto it = m_values.find(name);
      return it == m_values.end() ? 0 : it->second;
   }
   void SetValue(const string& name, int v) { m_values[name] = v; }

private:
   ~Settings() = default;
   std::map<string, int> m_values;
};

#define PSC_VAR_SET_Spike2_Settings(variant, value) PSC_VAR_SET_object(Settings, variant, value)
PSC_CLASS_START(Spike2_Settings, Settings)
   PSC_PROP_RW_ARRAY1(int, Value, string)
PSC_CLASS_END()

class Game
{
   PSC_IMPLEMENT_REFCOUNT()
public:
   explicit Game(Settings* settings) : m_settings(settings) { m_settings->AddRef(); }
   Settings* GetSettings() const { m_settings->AddRef(); return m_settings; }

private:
   ~Game() { m_settings->Release(); }
   Settings* m_settings;
};

#define PSC_VAR_SET_Spike2_Game(variant, value) PSC_VAR_SET_object(Game, variant, value)
PSC_CLASS_START(Spike2_Game, Game)
   PSC_PROP_R(Spike2_Settings, Settings)
PSC_CLASS_END()

///////////////////////////////////////////////////////////////////////////////
// The controller

class Controller
{
   PSC_IMPLEMENT_REFCOUNT()
public:
   Controller() : m_settings(new Settings())
   {
      LOGI("Spike2Vpx.Controller created"s);
      // now, not at Run: the switches a table sets before Run (its trough, at
      // Init) are kept by the Bridge and handed to the game when it is up
      m_sidecar.Start();
   }

   // ---- setup
   string GetVersion() const { return kVersion; }
   string GetGameName() const { return m_gameName; }
   void SetGameName(const string& name)
   {
      m_gameName = OneLine(name);
      LOGI("GameName = "s + m_gameName);
      m_sidecar.Tell("game "s + m_gameName);
   }
   string GetROMName() const { return m_gameName; }
   string GetSplashInfoLine() const { return m_splash; }
   void SetSplashInfoLine(const string& s) { m_splash = s; }
   bool GetHandleKeyboard() const { return m_handleKeyboard; }
   void SetHandleKeyboard(bool v) { m_handleKeyboard = v; }
   int32_t GetHandleMechanics() const { return m_handleMechanics; }
   void SetHandleMechanics(int32_t v) { m_handleMechanics = v; }
   bool GetHidden() const { return m_hidden; }
   void SetHidden(bool v) { m_hidden = v; }
   // Window options of VPinMAME's DMD window: nothing to show, kept for reading back.
   bool GetShowTitle() const { return m_showTitle; }
   void SetShowTitle(bool v) { m_showTitle = v; }
   bool GetShowFrame() const { return m_showFrame; }
   void SetShowFrame(bool v) { m_showFrame = v; }
   bool GetShowDMDOnly() const { return m_showDMDOnly; }
   void SetShowDMDOnly(bool v) { m_showDMDOnly = v; }
   bool GetDoubleSize() const { return false; }
   void SetDoubleSize(bool) { }
   bool GetLockDisplay() const { return false; }
   void SetLockDisplay(bool) { }
   Settings* GetSettings() const { m_settings->AddRef(); return m_settings; }
   Game* GetGames(const string&) const { return new Game(m_settings); }
   void ShowOptsDialog() { }
   void ShowOptsDialog(int32_t) { }

   // ---- run
   void Run() { Run(0, 0); }
   void Run(int32_t hwnd) { Run(hwnd, 0); }
   void Run(int32_t, int)
   {
      LOGI("Run "s + m_gameName);
      if (!m_sidecar.Up())
      {
         PSC_FAIL("Spike2Vpx.Controller: no sidecar (see the log): the game is not started");
         return;
      }
      // Run returns at once; the Bridge starts the game (or finds the one up)
      // and attaches when it is up, as on Windows
      const string r = m_sidecar.Ask("run"s, 60000, "err the sidecar did not answer"s);
      if (r != "ok")
      {
         LOGE("Run failed: "s + r);
         PSC_FAIL("Spike2Vpx.Controller: %s", r.size() > 4 ? r.c_str() + 4 : r.c_str());
         return;
      }
      m_running = true;
      StartLcd();
   }
   void Stop()
   {
      if (!m_running)
         return;
      StopLcd();
      LOGI("Stop after "s + std::to_string(m_switchEdges) + " switch edge(s), "s + std::to_string(m_polls) + " poll(s), "s
         + std::to_string(m_lampChanges) + " lamp and "s + std::to_string(m_solChanges) + " solenoid change(s)"s);
      m_running = false;
      // what the Bridge started (watch.sh) it stops: killgame.sh, ~10 s
      m_sidecar.Ask("stop"s, 150000, "err"s);
   }
   bool GetRunning() const { return m_running; }
   bool GetPause() const { return m_paused; }
   void SetPause(bool v)
   {
      if (v != m_paused)
         LOGI(v ? "Pause"s : "Resume"s);
      m_paused = v;
      m_sidecar.Tell(v ? "pause 1"s : "pause 0"s);
   }
   void SetTimeFence(double) { }

   // ---- machine state
   bool GetSwitch(int n) { return AskInt(m_sidecar, "getsw "s + std::to_string(n)) != 0; }
   void SetSwitch(int n, bool v)
   {
      // every set goes through (the Bridge drops repeats); the count is edges
      bool& s = m_switches[n];
      if (s != v)
      {
         s = v;
         m_switchEdges++;
      }
      m_sidecar.Tell("sw "s + std::to_string(n) + (v ? " 1"s : " 0"s));
   }
   int32_t GetLamp(int n) { return AskInt(m_sidecar, "lamp "s + std::to_string(n)); }

   // ---- the batched calls (padmigrate's generated script): one round trip
   // where the table made one per lamp or switch. The script asks
   // PadBatchVersion first and uses the single calls when it isn't there.
   int32_t GetPadBatchVersion() const { return 1; }
   void PadSwitchBatch(const std::vector<int>& edges)
   {
      string line = "swbatch"s;
      for (size_t i = 0; i + 1 < edges.size(); i += 2)
      {
         const bool v = edges[i + 1] != 0;
         bool& s = m_switches[edges[i]];
         if (s != v)
         {
            s = v;
            m_switchEdges++;
         }
         line += " "s + std::to_string(edges[i]) + (v ? " 1"s : " 0"s);
      }
      m_sidecar.Tell(line);
   }
   std::vector<int32_t> PadGetSwitches(const std::vector<int>& numbers)
   {
      string line = "getsws"s;
      for (int n : numbers)
         line += " "s + std::to_string(n);
      std::vector<int32_t> out(numbers.size(), 0);
      if (numbers.empty() || !m_sidecar.Up())
         return out;
      const string reply = m_sidecar.Ask(line);
      size_t i = 0;
      for (size_t at = 0; at < reply.size() && i < out.size(); i++)
      {
         out[i] = atoi(reply.c_str() + at) != 0;
         at = reply.find(' ', at);
         if (at == string::npos)
            break;
         at++;
      }
      return out;
   }
   void PadFrameLamps(const std::vector<int>& lights, const std::vector<int>& callbacks)
   {
      // the lamps the table shows: the Bridge leaves the rest out of a frame
      std::set<int> lamps(lights.begin(), lights.end());
      lamps.insert(callbacks.begin(), callbacks.end());
      string line = "framelamps"s;
      for (int n : lamps)
         line += " "s + std::to_string(n);
      m_sidecar.Tell(line);
   }
   std::vector<std::array<int32_t, 2>> GetPadLampFrame()
   {
      m_polls++;
      if (!m_sidecar.Up())
         return {};
      auto rows = ParsePairs(m_sidecar.Ask("lampframe"s));
      m_lampChanges += rows.size();
      return rows;
   }
   bool GetSolenoid(int n) { return AskInt(m_sidecar, "sol "s + std::to_string(n)) != 0; }
   int32_t GetGetMech(int n) { return AskInt(m_sidecar, "mech "s + std::to_string(n)); }
   void SetMech(int, int32_t) { }
   int32_t GetDip(int) const { return 0; }
   void SetDip(int, int32_t) { }
   int32_t GetSolMask(int) const { return 0; }
   void SetSolMask(int, int32_t) { }

   // ---- what changed since the last poll (the Bridge's own bookkeeping:
   // a coil pulse between two polls is reported on, then off)
   std::vector<std::array<int32_t, 2>> GetChangedLamps()
   {
      m_polls++;
      if (!m_sidecar.Up())
         return {};
      auto rows = ParsePairs(m_sidecar.Ask("lamps"s));
      m_lampChanges += rows.size();
      return rows;
   }
   std::vector<std::array<int32_t, 2>> GetChangedSolenoids()
   {
      if (!m_sidecar.Up())
         return {};
      auto rows = ParsePairs(m_sidecar.Ask("sols"s));
      m_solChanges += rows.size();
      return rows;
   }
   std::vector<std::array<int32_t, 2>> GetChangedGIStrings() { return {}; }
   std::vector<std::array<int32_t, 2>> GetChangedPDLeds() { return {}; }
   std::vector<std::array<int32_t, 3>> GetChangedLEDs() { return {}; }
   std::vector<std::array<int32_t, 3>> GetChangedNVRAM() { return {}; }
   std::vector<uint8_t> GetNVRAM() const { return {}; }
   int GetRawDmdWidth() const { return 0; }
   int GetRawDmdHeight() const { return 0; }
   std::vector<uint8_t> GetRawDmdPixels() const { return {}; }
   std::vector<int32_t> GetRawDmdColoredPixels() const { return {}; }

   // ---- SPIKE 2 VPX's own: DOF (PADSPIKE2.vbs, and a prepared table's
   // shadow script) and the B2S backglass. The sidecar hosts DOF through
   // VPX's libdof.so, as padcontroller.py does with dof64.dll on Windows;
   // VPX's own DOF plugin only drives controllers it is told about, and this
   // one tells it nothing, so the two never share the devices.
   static constexpr int kDofInitMs = 60000;   // past DofHost.INIT_WAIT_S: a late reply drops the sidecar
   bool PadDOFInit(const string& rom, const string& table) { return PadDOFInit(rom, table, ""s); }
   bool PadDOFInit(const string& rom, const string& table, const string& nativeRun)
   {
      return m_sidecar.Ask(Fields({ "dofinit"s, rom, table, nativeRun }), kDofInitMs, "0"s) == "1";
   }
   bool PadShadowDOFInit(const string& nativeRun, bool legacyPlayer) { return PadShadowDOFInit(nativeRun, legacyPlayer, ""s); }
   bool PadShadowDOFInit(const string& nativeRun, bool legacyPlayer, const string& rom)
   {
      return m_sidecar.Ask(Fields({ "shadowdofinit"s, nativeRun, legacyPlayer ? "1"s : "0"s, rom }), kDofInitMs, "0"s) == "1";
   }
   void PadDOF(const string& kind, int32_t number, int32_t value)
   {
      m_sidecar.Tell("dof "s + (kind.empty() || kind[0] <= ' ' ? 'E' : kind[0]) + ' ' + std::to_string(number) + ' ' + std::to_string(value));
   }
   void PadDOFFinish() { m_sidecar.Tell("doffinish"s); }
   void PadB2SDOF(int32_t number, int32_t value) { m_sidecar.Tell("b2sdof "s + std::to_string(number) + ' ' + std::to_string(value)); }
   // True while DOF is up here: the table's B2S DOF route then comes to
   // PadB2SDOF instead of the backglass
   bool GetPadManagedB2SDOF() { return AskInt(m_sidecar, "manageddof"s) != 0; }
   // No PadB2S: PADSPIKE2.vbs passes it the B2S.Server object, and VPX would
   // convert that object to the declared argument type by calling its default
   // member, which recurses in Wine's vbscript until the stack overflows. The
   // script calls it under On Error Resume Next, so a missing member does
   // nothing. The backglass is reached through VPX's B2S plugin later.
   void PadB2SFinish() { }
   void SetPadNote(const string& note)
   {
      LOGW("table: "s + note);
      m_sidecar.Tell("note "s + OneLine(note));
   }
   string GetPadStatus() { return m_sidecar.Ask("status"s, 5000, "{}"s); }
   bool GetPadExternalStartup() const { return true; }

private:
   static void StartLcd();
   static void StopLcd();

   ~Controller()
   {
      Stop();
      m_sidecar.Close();
      m_settings->Release();
      LOGI("Spike2Vpx.Controller released"s);
   }

   Sidecar m_sidecar;

   Settings* m_settings;
   string m_gameName, m_splash;
   bool m_handleKeyboard = false, m_hidden = false, m_showTitle = false, m_showFrame = false, m_showDMDOnly = false;
   int32_t m_handleMechanics = 0;
   bool m_running = false, m_paused = false;
   std::map<int, bool> m_switches;
   unsigned int m_switchEdges = 0, m_polls = 0;
   size_t m_lampChanges = 0, m_solChanges = 0;
};

PSC_CLASS_START(Spike2_Controller, Controller)
   // setup
   PSC_PROP_R(string, Version)
   PSC_PROP_RW(string, GameName)
   PSC_PROP_R(string, ROMName)
   PSC_PROP_RW(string, SplashInfoLine)
   PSC_PROP_RW(bool, HandleKeyboard)
   PSC_PROP_RW(int32, HandleMechanics)
   PSC_PROP_RW(bool, Hidden)
   PSC_PROP_RW(bool, ShowTitle)
   PSC_PROP_RW(bool, ShowFrame)
   PSC_PROP_RW(bool, ShowDMDOnly)
   PSC_PROP_RW(bool, DoubleSize)
   PSC_PROP_RW(bool, LockDisplay)
   PSC_PROP_R(Spike2_Settings, Settings)
   PSC_PROP_R_ARRAY1(Spike2_Game, Games, string)
   PSC_FUNCTION0(void, ShowOptsDialog)
   PSC_FUNCTION1(void, ShowOptsDialog, int32)
   // run
   PSC_FUNCTION0(void, Run)
   PSC_FUNCTION1(void, Run, int32)
   PSC_FUNCTION2(void, Run, int32, int)
   PSC_FUNCTION0(void, Stop)
   PSC_PROP_R(bool, Running)
   PSC_PROP_RW(bool, Pause)
   PSC_PROP_W(double, TimeFence)
   // machine state
   PSC_PROP_RW_ARRAY1(bool, Switch, int)
   PSC_PROP_R_ARRAY1(int32, Lamp, int)
   PSC_PROP_R_ARRAY1(bool, Solenoid, int)
   PSC_PROP_R_ARRAY1(int32, GetMech, int)
   PSC_PROP_W_ARRAY1(int32, Mech, int)
   PSC_PROP_RW_ARRAY1(int32, Dip, int)
   PSC_PROP_RW_ARRAY1(int32, SolMask, int)
   S2_ROWS(ChangedLamps, 2, 0)
   S2_ROWS(PadLampFrame, 2, 0)
   PSC_PROP_R(int32, PadBatchVersion)
   members.push_back({ { "PadSwitchBatch" }, { "void" }, 1, { { "Spike2_InArray" } },
      [](void* me, int, ScriptVariant* pArgs, ScriptVariant*) {
         static_cast<_BindedClass*>(me)->PadSwitchBatch(InArray(pArgs[0])); } });
   members.push_back({ { "PadFrameLamps" }, { "void" }, 2, { { "Spike2_InArray" }, { "Spike2_InArray" } },
      [](void* me, int, ScriptVariant* pArgs, ScriptVariant*) {
         static_cast<_BindedClass*>(me)->PadFrameLamps(InArray(pArgs[0]), InArray(pArgs[1])); } });
   members.push_back({ { "PadGetSwitches" }, { "Spike2_IntArray" }, 1, { { "Spike2_InArray" } },
      [](void* me, int, ScriptVariant* pArgs, ScriptVariant* pRet) {
         PSC_VAR_SET_Spike2_IntArray(*pRet, static_cast<_BindedClass*>(me)->PadGetSwitches(InArray(pArgs[0]))); } });
   S2_ROWS(ChangedSolenoids, 2, 0)
   S2_ROWS(ChangedGIStrings, 2, 0)
   S2_ROWS(ChangedPDLeds, 2, 0)
   S2_ROWS(ChangedLEDs, 3, 2, { "int" }, { "int" })
   S2_ROWS(ChangedLEDs, 3, 3, { "int" }, { "int" }, { "int" })
   S2_ROWS(ChangedLEDs, 3, 4, { "int" }, { "int" }, { "int" }, { "int" })
   S2_ROWS(ChangedNVRAM, 3, 0)
   PSC_PROP_R(Spike2_ByteArray, NVRAM)
   PSC_PROP_R(int, RawDmdWidth)
   PSC_PROP_R(int, RawDmdHeight)
   PSC_PROP_R(Spike2_ByteArray, RawDmdPixels)
   PSC_PROP_R(Spike2_IntArray, RawDmdColoredPixels)
   // SPIKE 2 VPX's own
   PSC_FUNCTION2(bool, PadDOFInit, string, string)
   PSC_FUNCTION3(bool, PadDOFInit, string, string, string)
   PSC_FUNCTION2(bool, PadShadowDOFInit, string, bool)
   PSC_FUNCTION3(bool, PadShadowDOFInit, string, bool, string)
   PSC_FUNCTION3(void, PadDOF, string, int32, int32)
   PSC_FUNCTION0(void, PadDOFFinish)
   PSC_FUNCTION2(void, PadB2SDOF, int32, int32)
   PSC_PROP_R(bool, PadManagedB2SDOF)
   PSC_FUNCTION0(void, PadB2SFinish)
   PSC_PROP_W(string, PadNote)
   PSC_PROP_R(string, PadStatus)
   PSC_PROP_R(bool, PadExternalStartup)
PSC_CLASS_END()

///////////////////////////////////////////////////////////////////////////////
// Plugin lifecycle

static const MsgPluginAPI* msgApi = nullptr;
static ScriptablePluginAPI* scriptApi = nullptr;
static unsigned int getScriptApiMsgId = 0, getDisplaysMsgId = 0, displaysChangedMsgId = 0;
static uint32_t endpointId = 0;

static DisplayFrame MSGPIAPI LcdRenderFrame(void*) { return lcd.RenderFrame(); }

static void MSGPIAPI OnGetDisplays(const unsigned int, void*, void* data)
{
   if (!lcd.Active())
      return;
   auto& msg = *static_cast<GetDisplaySrcMsg*>(data);
   const unsigned int slot = msg.count++;
   if (slot >= msg.maxEntryCount)
      return;
   DisplaySrcId d {};
   d.id.endpointId = endpointId;
   d.width = PADLCD_FRAME_WIDTH;
   d.height = PADLCD_FRAME_HEIGHT;
   d.hardware = CTLPI_DISPLAY_HARDWARE_LCD_DISPLAY;
   d.frameFormat = CTLPI_DISPLAY_FORMAT_SRGB888;
   d.GetRenderFrame = LcdRenderFrame;
   msg.entries[slot] = d;
}

void Controller::StartLcd()
{
   lcd.Start();
   msgApi->BroadcastMsg(endpointId, displaysChangedMsgId, nullptr);
   LOGI("LCD offered to VPX as a 640x360 display (frames from "s + LcdSource::FramePath() + ")"s);
}

void Controller::StopLcd()
{
   if (!lcd.Active())
      return;
   LOGI("LCD: "s + std::to_string(lcd.Frames()) + " frame(s) received"s);
   lcd.Stop();
   msgApi->BroadcastMsg(endpointId, displaysChangedMsgId, nullptr);
}

PSC_ERROR_IMPLEMENT(scriptApi);

LPI_IMPLEMENT_CPP

}

using namespace Spike2;

static void RegisterTypes(ScriptablePluginAPI* api, bool reg)
{
   auto cls = [api, reg](ScriptClassDef* scd) { reg ? api->RegisterScriptClass(scd) : api->UnregisterScriptClass(scd); };
   auto arr = [api, reg](ScriptArrayDef* sad) { reg ? api->RegisterScriptArrayType(sad) : api->UnregisterScriptArrayType(sad); };
   if (reg)
   {
      RegisterSpike2_IntArray2D(arr);
      RegisterSpike2_ByteArray(arr);
      RegisterSpike2_IntArray(arr);
      RegisterSpike2_InArray(arr);
      RegisterSpike2_Settings(cls);
      RegisterSpike2_Game(cls);
      RegisterSpike2_Controller(cls);
   }
   else
   {
      UnregisterSpike2_Controller(cls);
      UnregisterSpike2_Game(cls);
      UnregisterSpike2_Settings(cls);
      UnregisterSpike2_InArray(arr);
      UnregisterSpike2_IntArray(arr);
      UnregisterSpike2_ByteArray(arr);
      UnregisterSpike2_IntArray2D(arr);
   }
}

MSGPI_EXPORT void MSGPIAPI Spike2PluginLoad(const uint32_t sessionId, const MsgPluginAPI* api)
{
   msgApi = api;
   endpointId = sessionId;
   LPISetup(endpointId, msgApi);
   msgApi->RegisterSetting(endpointId, &rigFolderProp);
   msgApi->RegisterSetting(endpointId, &pythonProp);
   msgApi->RegisterSetting(endpointId, &showGameWindowProp);
   getDisplaysMsgId = msgApi->GetMsgID(CTLPI_NAMESPACE, CTLPI_DISPLAY_GET_SRC_MSG);
   displaysChangedMsgId = msgApi->GetMsgID(CTLPI_NAMESPACE, CTLPI_DISPLAY_ON_SRC_CHG_MSG);
   msgApi->SubscribeMsg(endpointId, getDisplaysMsgId, OnGetDisplays, nullptr);
   getScriptApiMsgId = msgApi->GetMsgID(SCRIPTPI_NAMESPACE, SCRIPTPI_MSG_GET_API);
   msgApi->BroadcastMsg(endpointId, getScriptApiMsgId, &scriptApi);
   if (scriptApi == nullptr)
   {
      LOGE("no scriptable API from the host: Spike2Vpx.Controller is not available"s);
      return;
   }
   VPXPluginAPI* vpxApi = nullptr;
   const unsigned int getVpxApiId = msgApi->GetMsgID(VPXPI_NAMESPACE, VPXPI_MSG_GET_API);
   msgApi->BroadcastMsg(endpointId, getVpxApiId, &vpxApi);
   msgApi->ReleaseMsgID(getVpxApiId);
   if (vpxApi != nullptr)
   {
      VPXInfo info {};
      vpxApi->GetVpxInfo(&info);
      vpxPath = info.path ? info.path : "";
      vpxPrefPath = info.prefPath ? info.prefPath : "";
   }
   RegisterTypes(scriptApi, true);
   Spike2_Controller_SCD->CreateObject = []() { return static_cast<void*>(new Controller()); };
   scriptApi->SubmitTypeLibrary(endpointId);
   scriptApi->SetCOMObjectOverride("Spike2Vpx.Controller", Spike2_Controller_SCD);
   LOGI("SPIKE 2 plugin loaded: CreateObject(\"Spike2Vpx.Controller\") is answered here"s);
}

MSGPI_EXPORT void MSGPIAPI Spike2PluginUnload()
{
   if (scriptApi != nullptr)
   {
      scriptApi->SetCOMObjectOverride("Spike2Vpx.Controller", nullptr);
      RegisterTypes(scriptApi, false);
   }
   lcd.Stop();
   msgApi->UnsubscribeMsg(getDisplaysMsgId, OnGetDisplays, nullptr);
   msgApi->ReleaseMsgID(getDisplaysMsgId);
   msgApi->ReleaseMsgID(displaysChangedMsgId);
   msgApi->ReleaseMsgID(getScriptApiMsgId);
   scriptApi = nullptr;
   msgApi = nullptr;
}
