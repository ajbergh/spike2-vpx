// SPIKE 2 VPX's cabinet strip plugin for Visual Pinball X.
//
// Reads the lamp and solenoid brightness that the VPMU plugin reports, works out the color and brightness of
// each part of a cabinet strip, and sends them to VPX's DOF plugin as "E" events. The app writes
// the zones file and the DOF rows for each launch. Tables and DOF files are not changed.
//
// The color math follows cabinet_strips / strip_events of Pinball Asset Decryptor
// (https://github.com/davidvanderburgh/pinball-asset-decryptor), MIT License,
// Copyright (c) 2026 David Vanderburgh.
//
// The VPX plugin headers this builds against are GPLv3+, so the built plugin is too.

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <sstream>
#include <string>
#include <unordered_map>
#include <vector>

#include <Windows.h>

#include "plugins/ControllerPlugin.h"
#include "plugins/LoggingPlugin.h"
#include "plugins/MsgPlugin.h"
#include "plugins/VPXPlugin.h"
#include "PinMAMEPlugin.h"

using namespace std::string_literals;

namespace Spike2Lights {

// red, orange, yellow, green, cyan, blue, purple, white: the order of a zone's E numbers
constexpr int COLOURS = 8;
constexpr int WHITE = COLOURS - 1;
// marks a solenoid's number among the lamp numbers
constexpr uint32_t SOLENOID = 0x80000000u;
// Quick attack keeps hits responsive; release gives a lit strip a short fall-off.
constexpr double ATTACK_SECONDS = 0.030;
constexpr double RELEASE_SECONDS = 0.250;
// A long stall (loading, alt-tab) should not jump an envelope straight to its target.
constexpr double MAX_FRAME_SECONDS = 0.100;
// A changed hue waits until it holds, then fades the old colour out before the new one attacks.
constexpr double COLOUR_HOLD_SECONDS = 0.060;
constexpr double COLOUR_FADE_SECONDS = 0.050;

struct Pixel { uint32_t lamp[3]; };
struct Zone {
   int first;
   int percent;
   std::vector<Pixel> pixels;
   int colour = -1;
   int candidateColour = -1;
   double candidateSeconds = 0.0;
   int nextColour = -1;
   double brightness = 0.0;
};
struct B2SEvent { uint8_t type; int32_t index; int32_t value; };
struct Lamp { void* context; void(MSGPIAPI* get)(void*, void*); };

static const MsgPluginAPI* msgApi = nullptr;
static uint32_t endpointId = 0;
static unsigned int onFrameId, onGameStartId, onGameEndId, onSourcesId, getSourcesId, b2sId;
static std::vector<Zone> zones;
static std::unordered_map<uint32_t, Lamp> lamps;
static std::unordered_map<int, int> sent; // E number -> value
// A table that does not ask for levels reports each light as 0 or 1: the zones file says "switched" for
// games whose tables may do that. Once any level above 1 is seen, 1 is a level like any other.
static bool switched, levelled;
static std::chrono::steady_clock::time_point lastFrame, lastRefresh;

MSGPI_STRING_VAL_SETTING(zonesProp, "Zones", "Zones file", "Written by SPIKE 2 VPX for each game", false, "", 2048);

LPI_USE_CPP();
LPI_IMPLEMENT_CPP

// The color of a lit mix: white when its channels are near alike, else the nearest hue.
static int colourOf(double r, double g, double b)
{
   const double top = std::max({ r, g, b }), bottom = std::min({ r, g, b });
   if (bottom >= 0.55 * top)
      return WHITE;
   // The same arithmetic as Python's colorsys, so a mix on a boundary picks the same color as PAD.
   const double high = top / 255.0, span = high - bottom / 255.0;
   const double rc = (high - r / 255.0) / span, gc = (high - g / 255.0) / span, bc = (high - b / 255.0) / span;
   double turn = std::fmod((top == r ? bc - gc : top == g ? 2.0 + rc - bc : 4.0 + gc - rc) / 6.0, 1.0);
   if (turn < 0)
      turn += 1.0;
   const double hue = turn * 360.0;
   constexpr double upto[] = { 15, 45, 75, 150, 200, 260, 330 };
   for (int i = 0; i < 7; i++)
      if (hue < upto[i])
         return i;
   return 0;
}

// The color of a zone (-1: dark) and its brightness, from each pixel's red, green and blue levels.
// The color is that of the lit pixels together, at the brightness of the brightest, in fine steps.
static void zoneColour(const uint8_t* levels, int pixels, int percent, int& colour, int& value)
{
   int sum[3] = { 0, 0, 0 }, top = 0;
   for (int p = 0; p < pixels; p++)
      for (int c = 0; c < 3; c++) {
         sum[c] += levels[p * 3 + c];
         top = std::max<int>(top, levels[p * 3 + c]);
      }
   const int most = std::max({ sum[0], sum[1], sum[2] });
   colour = -1;
   value = 0;
   if (most == 0)
      return;
   if (percent <= 0)
      return;
   colour = colourOf(std::nearbyint(sum[0] * 255.0 / most), std::nearbyint(sum[1] * 255.0 / most),
      std::nearbyint(sum[2] * 255.0 / most));
   value = std::clamp<int>(static_cast<int>(std::lround(top * percent / 100.0)), 1, 255);
}

// Move a zone's brightness toward its target: quick attack, slower release.
static double approachLevel(double current, int target, double seconds)
{
   const double change = 255.0 * std::max(0.0, seconds);
   if (target > current)
      return std::min<double>(target, current + change / ATTACK_SECONDS);
   if (target < current)
      return std::max<double>(target, current - change / RELEASE_SECONDS);
   return current;
}

// Fade the old colour out over a short fixed span when the hue changes.
static double fadeLevel(double current, double seconds)
{
   return std::max(0.0, current - 255.0 * std::max(0.0, seconds) / COLOUR_FADE_SECONDS);
}

// zone <first E number> <brightness percent> <red,green,blue lamp numbers>...
// A number starting with s is a solenoid's.
static std::vector<Zone> readZones(const std::filesystem::path& path)
{
   std::vector<Zone> result;
   std::ifstream file(path);
   std::string line;
   while (std::getline(file, line)) {
      std::istringstream words(line);
      std::string keyword, pixel;
      if (line.rfind("switched", 0) == 0)
         switched = true;
      Zone zone {};
      if (!(words >> keyword >> zone.first >> zone.percent) || keyword != "zone")
         continue;
      while (words >> pixel) {
         Pixel p {};
         std::istringstream numbers(pixel);
         std::string number;
         int found = 0;
         for (; found < 3 && std::getline(numbers, number, ','); found++) {
            const bool solenoid = !number.empty() && number[0] == 's';
            uint32_t value;
            if (sscanf_s(number.c_str() + (solenoid ? 1 : 0), "%u", &value) != 1)
               break;
            p.lamp[found] = value | (solenoid ? SOLENOID : 0);
         }
         if (found == 3)
            zone.pixels.push_back(p);
      }
      if (!zone.pixels.empty())
         result.push_back(std::move(zone));
   }
   return result;
}

static void refreshLamps()
{
   lamps.clear();
   GetStateSrcMsg query = { 0, 0, nullptr };
   msgApi->BroadcastMsg(endpointId, getSourcesId, &query);
   if (query.count == 0)
      return;
   std::vector<StateSrcId> sources(query.count);
   query = { static_cast<unsigned int>(sources.size()), 0, sources.data() };
   msgApi->BroadcastMsg(endpointId, getSourcesId, &query);
   sources.resize(std::min<size_t>(query.count, sources.size()));
   for (const StateSrcId& source : sources) {
      if (source.id.resId != PMPI_GROUP_VPM_LAMP && source.id.resId != PMPI_GROUP_VPM_SOLENOID)
         continue;
      const uint32_t kind = source.id.resId == PMPI_GROUP_VPM_SOLENOID ? SOLENOID : 0;
      for (unsigned int i = 0; i < source.nStates; i++) {
         const StateDef& state = source.stateDefs[i];
         if (state.dataFormat == CTLPI_STATE_FORMAT_UINT8 && state.GetState)
            lamps[state.mappingId | kind] = { state.callContext, state.GetState };
      }
   }
}

static void send(int number, int value)
{
   B2SEvent event = { 'E', number, value };
   msgApi->BroadcastMsg(endpointId, b2sId, &event);
}

static void update(bool refresh, double seconds)
{
   std::vector<uint8_t> levels;
   for (Zone& zone : zones) {
      levels.assign(zone.pixels.size() * 3, 0);
      for (size_t p = 0; p < zone.pixels.size(); p++)
         for (int c = 0; c < 3; c++)
            if (const auto lamp = lamps.find(zone.pixels[p].lamp[c]); lamp != lamps.end()) {
               uint8_t& level = levels[p * 3 + c];
               lamp->second.get(lamp->second.context, &level);
               levelled = levelled || level > 1;
               if (switched && !levelled && level == 1)
                  level = 255;
            }
      int targetColour, targetValue;
      zoneColour(levels.data(), static_cast<int>(zone.pixels.size()), zone.percent,
         targetColour, targetValue);
      if (zone.nextColour >= 0) {
         zone.brightness = fadeLevel(zone.brightness, seconds);
         if (zone.brightness <= 0.0) {
            zone.brightness = 0.0;
            zone.colour = zone.nextColour;
            zone.nextColour = -1;
         }
      } else if (targetColour == zone.colour) {
         zone.candidateColour = -1;
         zone.candidateSeconds = 0.0;
         zone.brightness = approachLevel(zone.brightness, targetValue, seconds);
      } else if (targetColour < 0) {
         zone.candidateColour = -1;
         zone.candidateSeconds = 0.0;
         zone.brightness = approachLevel(zone.brightness, 0, seconds);
         if (zone.brightness == 0.0)
            zone.colour = -1;
      } else if (zone.colour < 0) {
         zone.candidateColour = -1;
         zone.candidateSeconds = 0.0;
         zone.colour = targetColour;
         zone.brightness = approachLevel(zone.brightness, targetValue, seconds);
      } else {
         // Keep the old hue until the new one holds, then fade it out before switching.
         if (zone.candidateColour == targetColour)
            zone.candidateSeconds += seconds;
         else {
            zone.candidateColour = targetColour;
            zone.candidateSeconds = seconds;
         }
         if (zone.candidateSeconds >= COLOUR_HOLD_SECONDS) {
            zone.nextColour = targetColour;
            zone.candidateColour = -1;
            zone.candidateSeconds = 0.0;
            zone.brightness = fadeLevel(zone.brightness, seconds);
            if (zone.brightness <= 0.0) {
               zone.brightness = 0.0;
               zone.colour = zone.nextColour;
               zone.nextColour = -1;
            }
         }
      }
      int value = std::clamp(static_cast<int>(std::lround(zone.brightness)), 0, 255);
      if (value == 0) {
         zone.brightness = 0.0;
         if (zone.nextColour >= 0) {
            zone.colour = zone.nextColour;
            zone.nextColour = -1;
         } else if (targetColour < 0)
            zone.colour = -1;
      }
      for (int i = 0; i < COLOURS; i++) {
         const int number = zone.first + i, now = i == zone.colour ? value : 0;
         int& last = sent[number]; // starts at 0, as DOF does
         // Lit events repeat: DOF may still have been starting when one was first sent.
         if (now != last || (refresh && now)) {
            last = now;
            send(number, now);
         }
      }
   }
}

static void MSGPIAPI onFrame(const unsigned int, void*, void*)
{
   if (zones.empty() || lamps.empty())
      return;
   const auto now = std::chrono::steady_clock::now();
   if (now - lastFrame < std::chrono::milliseconds(15))
      return;
   const double seconds = std::clamp(
      std::chrono::duration<double>(now - lastFrame).count(), 0.0, MAX_FRAME_SECONDS);
   lastFrame = now;
   const bool refresh = now - lastRefresh >= std::chrono::seconds(1);
   if (refresh)
      lastRefresh = now;
   update(refresh, seconds);
}

static void MSGPIAPI onSources(const unsigned int, void*, void*)
{
   refreshLamps(); // the old state pointers are no longer valid
}

static std::filesystem::path fromUtf8(const char* text)
{
   const int size = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, text, -1, nullptr, 0);
   if (size <= 0)
      return std::filesystem::path(text); // not UTF-8: the system's code page
   std::wstring wide(size - 1, L'\0');
   MultiByteToWideChar(CP_UTF8, 0, text, -1, wide.data(), size);
   return wide;
}

static void MSGPIAPI onGameStart(const unsigned int, void*, void*)
{
   lastFrame = lastRefresh = std::chrono::steady_clock::now();
   sent.clear();
   switched = levelled = false;
   zones = readZones(fromUtf8(zonesProp_Get()));
   refreshLamps();
   LPI_LOGI_CPP("Spike2Lights: "s + std::to_string(zones.size()) + " strip zones"s);
}

static void MSGPIAPI onGameEnd(const unsigned int, void*, void*)
{
   zones.clear();
   lamps.clear();
   sent.clear();
}

}

using namespace Spike2Lights;

// For the tests: the color math without a player.
extern "C" __declspec(dllexport) void Spike2LightsZoneColour(const uint8_t* levels, int pixels, int percent, int* colour, int* value)
{
   zoneColour(levels, pixels, percent, *colour, *value);
}

// For the tests: one attack/release smoothing step without a player.
extern "C" __declspec(dllexport) double Spike2LightsSmooth(double current, int target, double seconds)
{
   return approachLevel(current, target, seconds);
}

// For the tests: one short colour-change fade step without a player.
extern "C" __declspec(dllexport) double Spike2LightsColourFade(double current, double seconds)
{
   return fadeLevel(current, seconds);
}

MSGPI_EXPORT void MSGPIAPI Spike2LightsPluginLoad(const uint32_t sessionId, const MsgPluginAPI* api)
{
   msgApi = api;
   endpointId = sessionId;
   LPISetup(endpointId, msgApi);
   msgApi->RegisterSetting(endpointId, &zonesProp);
   onFrameId = msgApi->GetMsgID(VPXPI_NAMESPACE, VPXPI_EVT_ON_PREPARE_FRAME);
   onGameStartId = msgApi->GetMsgID(VPXPI_NAMESPACE, VPXPI_EVT_ON_GAME_START);
   onGameEndId = msgApi->GetMsgID(VPXPI_NAMESPACE, VPXPI_EVT_ON_GAME_END);
   onSourcesId = msgApi->GetMsgID(CTLPI_NAMESPACE, CTLPI_STATE_ON_SRC_CHG_MSG);
   getSourcesId = msgApi->GetMsgID(CTLPI_NAMESPACE, CTLPI_STATE_GET_SRC_MSG);
   b2sId = msgApi->GetMsgID("B2S", "OnStateChange:1");
   msgApi->SubscribeMsg(endpointId, onFrameId, onFrame, nullptr);
   msgApi->SubscribeMsg(endpointId, onGameStartId, onGameStart, nullptr);
   msgApi->SubscribeMsg(endpointId, onGameEndId, onGameEnd, nullptr);
   msgApi->SubscribeMsg(endpointId, onSourcesId, onSources, nullptr);
}

MSGPI_EXPORT void MSGPIAPI Spike2LightsPluginUnload()
{
   msgApi->UnsubscribeMsg(onFrameId, onFrame, nullptr);
   msgApi->UnsubscribeMsg(onGameStartId, onGameStart, nullptr);
   msgApi->UnsubscribeMsg(onGameEndId, onGameEnd, nullptr);
   msgApi->UnsubscribeMsg(onSourcesId, onSources, nullptr);
   for (const unsigned int id : { onFrameId, onGameStartId, onGameEndId, onSourcesId, getSourcesId, b2sId })
      msgApi->ReleaseMsgID(id);
   zones.clear();
   lamps.clear();
   sent.clear();
   msgApi = nullptr;
}
