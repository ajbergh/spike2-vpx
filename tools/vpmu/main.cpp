// Small process boundary around VPMU's C++ builder. The caller owns the staging folder.
#include "rombuild/builder.h"
#include "platform.h"
#include <iostream>

// The builder asks before it fetches a part VPMU does not ship. This helper never downloads.
namespace plat {
bool http_available() { return false; }
bool http_fetch(const std::string&, const std::string&, const std::string&,
                const std::function<bool(const char*, size_t)>&, int&, std::string&, Transfer*, int, const std::string&)
{
    return false;
}
}

// Inventory metadata is separate from the SPIKE 2 playback contract.
static void platforms()
{
    using namespace rombuild;
    auto emit = [](const char* platform, const char* id, const char* title,
                   std::span<const KnownFile> files) {
        std::cout << "platform\t" << platform << '\t' << id << '\t' << title << '\n';
        for (const auto& file : files)
            std::cout << "file\t" << (file.name[0] == '/' ? "root" : "") << file.name
                      << '\t' << file.size << '\t' << file.crc << '\n';
    };
    for (size_t i = 0; i < spike1_set_count; ++i) {
        const auto& s = spike1_sets[i];
        emit("spike1", s.set, s.title, s.files);
    }
    for (size_t i = 0; i < spike2_set_count; ++i) {
        const auto& s = spike2_sets[i];
        emit("spike2", s.set, s.title, {});
        if (s.also) {
            std::string text = s.also;
            const size_t split = text.find(' ');
            std::string alias = text.substr(0, split);
            std::string title = split == std::string::npos ? alias : text.substr(split + 1);
            if (title.size() >= 2 && title.front() == '(' && title.back() == ')')
                title = title.substr(1, title.size() - 2);
            emit("spike2", alias.c_str(), title.c_str(), {});
            std::cout << "alias_of\t" << s.set << "\t0\t0\n";
        }
    }
    auto cgc = [&](const CgcGame& game) { emit("cgc", game.set, game.title, game.roms); };
    cgc(pulp_fiction);
    cgc(cactus_canyon_115);
    cgc(cactus_canyon_117);
    cgc(pulp_fiction_104);
    for (const auto* game : wpc_remakes)
        cgc(*game);
    emit("totan", totan::set, totan::title, totan_files);
    for (size_t i = 0; i < spooky_game_count; ++i)
        emit("spooky", spooky_games[i].set, spooky_games[i].title, spooky_games[i].roms);
    for (size_t i = 0; i < proc_game_count; ++i)
        emit("proc", proc_games[i].set, proc_games[i].title, proc_games[i].roms);
    // A Godot game's set holds its program, or from Dune on the program's unlocked pack alone.
    auto godot = [&](const char* platform, const FastGame& game, const std::string& folder) {
        emit(platform, game.set, game.title, {});
        auto file = [&](const KnownFile& rom) {
            std::cout << "file\t" << folder << rom.name << '\t' << rom.size << '\t' << rom.crc << '\n';
        };
        file(game.lock.pack_at < 0 ? game.program : game.lock.pack);
        for (const auto& rom : game.roms)
            file(rom);
    };
    for (const auto& game : spooky_godot_games)
        godot("spooky", game, "game/");
    for (size_t i = 0; i < fast_game_count; ++i)
        godot("fast", fast_games[i], "");
    for (size_t i = 0; i < mpf_game_count; ++i)
        emit("mpf", mpf_games[i].set, mpf_games[i].title, mpf_games[i].roms);
    for (size_t i = 0; i < pb_game_count; ++i) {
        emit("pb", pb_games[i].set, pb_games[i].title, pb_games[i].roms);
        if (pb_games[i].maker)
            std::cout << "manufacturer\t" << pb_games[i].maker << "\t0\t0\n";
    }
#ifdef SPIKE2_VPMU_SPIKE3_SETS
    // Experimental SPIKE 3 sets (ajbergh/vpmu spike3-support): their self-contained root zip holds
    // a game executable whose SHA-256 identifies the release; an empty digest is unverified.
#define S3_SET(id, title, stem, folder, version, digest, large) \
    emit("spike3", #id, title " (" version ")", {}); \
    std::cout << "executable\tgames/" << folder << "/game\t" << digest << "\t0\n"; \
    std::cout << "version\t" << version << "\t0\t0\n";
#include "spike3_sets.inc"
#undef S3_SET
#endif
#ifdef SPIKE2_VPMU_PEDRETTI_KITS
    for (const auto* kit : pedretti_kits) {
        emit("pedretti", kit->set, kit->title, kit->roms);
        for (const auto& file : pedretti_root_files)
            std::cout << "required\troot" << file << "\t0\t0\n";
    }
#else
    emit("pedretti", fh2::set, fh2::title, fh2_roms);
    for (const auto& file : fh2::root_files)
        std::cout << "required\troot" << file << "\t0\t0\n";
#endif
}

int wmain(int argc, wchar_t** argv)
{
    try {
        if (argc == 2 && std::wstring(argv[1]) == L"--platforms") {
            platforms();
            return 0;
        }
        if (argc == 2 && std::wstring(argv[1]) == L"--catalog") {
            for (size_t i = 0; i < rombuild::spike2_set_count; ++i) {
                const auto& set = rombuild::spike2_sets[i];
                std::cout << "set\t" << set.set << '\t' << set.folder << '\t' << set.title << '\n';
                for (auto file : rombuild::spike2_roms(set))
                    std::cout << "rom\t" << file.name << '\t' << file.size << '\t' << file.crc << '\n';
            }
            return 0;
        }
        const bool machine = argc >= 4 && std::wstring(argv[1]) == L"--machine";
        if (!machine && (argc != 3 || !rombuild::spike2_is_download(u8(argv[1]))))
            throw std::runtime_error("Expected a .sdcard.raw image and an empty output directory.");
        std::vector<fs::path> inputs;
        for (int i = machine ? 2 : 1; i < argc - 1; ++i) {
            if (!fs::is_regular_file(argv[i]))
                throw std::runtime_error("Select regular files only.");
            inputs.emplace_back(argv[i]);
        }
        const fs::path output(argv[argc - 1]);
        if (!fs::is_directory(output) || !fs::is_empty(output))
            throw std::runtime_error("Output directory must be empty.");
        rombuild::Builder builder;
        builder.known_sets_only = true;
        builder.keep_existing = true;
        builder.log = [](const std::string& line) { std::cout << line << std::endl; };
        std::string last;
        builder.progress = [&](const std::string& stage, double fraction) {
            auto line = stage;
            if (fraction >= 0)
                line += " " + std::to_string(int(fraction * 100)) + "%";
            if (line != last)
                std::cout << (last = line) << std::endl;
        };
        builder.build(inputs, output);
        return 0;
    } catch (const std::exception& error) {
        std::cerr << error.what() << std::endl;
        return 1;
    }
}
