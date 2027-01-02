// SPDX-License-Identifier: GPL-3.0-or-later
// test-links: game
// Whom Diablo's and Baal's target choosers call in reach, through the REAL monster_update (the search, then
// Act4Ai::eval_chooser). game.exe's scores open with FUN_00622c40(boss, unit, 0) (FUN_005e8530 0x5e8545,
// FUN_005fbb00 0x5fbb14): in reach 100, else a clear line (FUN_005dd290, mask 4) 75, else 0, x 5 / 22. The
// neutral fallback asks the same (FUN_005e8f20 0x5e910e, FUN_005fbdd0 0x5fbf96). tools/emu/boss_chooser_reach.py
// runs game.exe's. Made-up rows: runs without the MPQs.
//
// `--chooser-reach CASES [--baal] [--player | --pet | --tentacle | --tentacle-head]` prints, per case `id px py mx my msize mwalk
// range nwalls [x y word]...` (subtiles: the boss, SizeX 3, at (px, py), the unit it scores at (mx, my) of SizeX
// `msize` (a player 2), the boss's MeleeRng `range`, `word` the collision word of a wall subtile; `mwalk`
// unread), `id 2` (in reach: score 22 with every other input 0), `id 1` (a clear line only: 17) or `id 0`
// (neither: 1). The class is read off the pick: a reference player far off behind a wall scores 19, then 10
// (its max damage), and the chooser takes whichever scores more. The unit is a good monster (list 8) unless
// --player or --pet; --tentacle makes it a tentacle (BaseId 0x102), --tentacle-head its head (0x105). The cases are tools/emu/player_reach.py's;
// diff against tools/emu/boss_chooser_reach.py's `game` output.
#include <ai.hpp>
#include <ai/units.hpp>
#include <case_input.hpp>
#include <ds1.hpp>
#include <gamedata.hpp>
#include <level.hpp>
#include <level_ids.hpp>
#include <monsters.hpp>
#include <npc.hpp>
#include <outdoor.hpp>
#include <rules.hpp>
#include <test_data.hpp>

#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <exception>
#include <fstream>
#include <sstream>
#include <string>
#include <string_view>
#include <tuple>
#include <utility>
#include <vector>

using namespace d2d::game;

namespace {

constexpr int kDiabloRow = 1, kBaalRow = 2, kGoodRow = 10, kNeutralRow = 11, kTentacleRow = 0x102, kHeadRow = 0x105;
constexpr int kTypeRows = 0x110;   // mon_bin 0..0x10f: in_reach's 0x102 / 0x105, and Bone Prison's 0x154.. stays unusable
constexpr int kCells = 40;
constexpr int kWidth = kCells * 5;
constexpr int kReferenceY = 150, kScreenY = 120;   // the reference player, and the sight wall (mask 4) it stands behind
constexpr std::uint32_t kNow = 50000;

enum class Kind : std::uint8_t { good, player, pet, tentacle, tentacle_head };

struct Pin { const char* line; bool baal; Kind kind; bool fallback; int answer; };
// game.exe's answers: tools/emu/boss_chooser_reach.py game on each line (V run). A --fallback pin's answer is 1
// when the chooser keeps the best (in reach, game.exe class 2), 0 when it takes the neutral (FUN_005e8f20
// 0x5e9113..0x5e9145: not in reach, no path).
constexpr Pin kPins[] = {
    { "1 30 30 33 30 2 0 3 0", false, Kind::good, false, 2 },             // side by side: in reach
    { "2 30 30 35 32 2 0 3 0", false, Kind::good, false, 2 },             // 5 across, 2 down: MeleeRng + 1 exactly, in reach
    { "3 30 30 36 30 2 0 3 0", false, Kind::good, false, 1 },             // 6 off: a clear line only
    { "4 30 30 50 30 2 0 3 1 40 30 4", false, Kind::good, false, 0 },     // 20 off behind a missile wall (4): neither
    { "5 30 30 35 30 2 0 3 1 33 30 1", false, Kind::good, false, 2 },     // a walk-only wall (1) isn't in mask 0x804
    { "6 30 30 33 30 2 0 3 0", false, Kind::player, false, 2 },           // a player side by side
    { "7 30 30 35 32 2 0 3 0", false, Kind::player, false, 2 },           // a player at the edge
    { "8 30 30 36 30 2 0 3 0", false, Kind::player, false, 1 },           // a player past it
    { "9 30 30 33 30 2 0 3 0", false, Kind::pet, false, 2 },              // a pet side by side
    { "10 30 30 35 32 2 0 3 0", false, Kind::pet, false, 2 },             // a pet at the edge
    { "11 30 30 36 30 2 0 3 0", false, Kind::pet, false, 1 },             // a pet past it
    { "12 30 30 33 30 3 0 3 0", false, Kind::tentacle, false, 2 },        // a tentacle side by side
    { "13 30 30 38 30 3 0 3 0", false, Kind::tentacle, false, 1 },        // a tentacle 8 off: past MeleeRng + 8's
    { "14 30 30 33 30 2 0 3 0", true, Kind::good, false, 2 },             // Baal, side by side
    { "15 30 30 35 32 2 0 3 0", true, Kind::good, false, 2 },             // Baal, at the edge
    { "16 30 30 36 30 2 0 3 0", true, Kind::good, false, 1 },             // Baal, past it
    { "17 30 30 34 30 2 0 3 0", false, Kind::player, true, 1 },           // the fallback: the best in reach is kept
    { "18 30 30 35 32 2 0 3 0", false, Kind::player, true, 1 },           // ... at the edge too
    { "19 30 30 36 30 2 0 3 0", false, Kind::player, true, 0 },           // past it, no path: the neutral
    { "30 30 30 33 30 3 0 3 0", false, Kind::tentacle_head, false, 2 },   // a tentacle head side by side
    { "31 30 30 33 30 3 0 3 0", false, Kind::tentacle, true, 1 },         // the fallback: a tentacle in reach is kept
    { "20 30 30 35 30 2 0 3 1 33 30 2048", false, Kind::good, false, 1 }, // a wall of mask 0x800 on the line: out of reach, line clear
    { "21 30 30 35 30 2 0 3 1 33 30 4", false, Kind::good, false, 0 },    // a missile wall (4) on the line: neither
    { "22 30 30 35 30 2 0 3 1 33 30 2048", false, Kind::player, false, 1 },
    { "23 30 30 35 30 2 0 3 1 33 30 2048", false, Kind::pet, false, 1 },
    { "24 30 30 35 30 2 0 3 1 33 30 2048", true, Kind::good, false, 1 },
    { "25 30 30 37 30 3 0 3 0", false, Kind::tentacle, false, 2 },        // a tentacle 7 off: within MeleeRng + 8
    { "26 30 30 36 30 3 0 3 1 33 30 4", false, Kind::tentacle, false, 2 },  // ... behind a wall: no line asked
    { "27 30 30 35 30 2 0 3 1 33 30 2048", false, Kind::player, true, 0 },  // the fallback: a wall on the line, the neutral
    { "28 30 30 35 30 2 0 3 1 33 30 4", true, Kind::good, false, 0 },     // Baal, a missile wall on the line
    { "29 30 30 37 37 3 0 3 0", false, Kind::tentacle, false, 2 },        // a tentacle 7 across, 7 down: MeleeRng + 7 exactly
    { "32 30 30 37 30 3 0 3 0", false, Kind::tentacle_head, false, 2 },   // a tentacle head 7 off: 0x105 as 0x102
    { "33 30 30 37 30 3 0 3 0", false, Kind::tentacle, true, 1 },         // the fallback: a tentacle 7 off is in reach, kept
    { "34 30 30 37 37 3 0 3 0", false, Kind::tentacle_head, true, 1 },    // ... a head at MeleeRng + 7 exactly too
};

// The centre of a subtile, in cells.
float centre(int subtile) { return (float(subtile) + 0.5f) / 5.f; }

d2d::test::TestData rows() {
    d2d::test::TestData fixture;
    auto& data = fixture.data;
    data.monsters.types.resize(kTypeRows);
    data.mon_npc.resize(kTypeRows);
    data.mon_bin.resize(kTypeRows);
    for (std::size_t index = 0; index < data.mon_bin.size(); ++index) data.mon_bin[index] = index;
    fixture.mon_level(1, 100, 10, 10, 10);
    for (const auto& [row, name, ai_name] : { std::tuple{ kDiabloRow, "diablo", "Diablo" }, std::tuple{ kBaalRow, "baalcrab", "BaalCrab" },
                                              std::tuple{ kGoodRow, "good", "Zombie" }, std::tuple{ kNeutralRow, "neutral", "Zombie" },
                                              std::tuple{ kTentacleRow, "tentacle1", "Tentacle" }, std::tuple{ kHeadRow, "tentaclehead1", "TentacleHead" } }) {
        auto& type = fixture.monster(row, name, row);
        type.ai_name = ai_name;
        type.size = row == kDiabloRow || row == kBaalRow ? 3 : 2;
        type.threat = 10;
        type.melee_rng = 3;
        type.can_walk = true;
        type.velocity = 4;
        for (auto& per_difficulty : type.diff) {
            per_difficulty.aidist = 2000;
            per_difficulty.aidel = 15;
            per_difficulty.aip = { 50, 50, 50, 50, 50, 50, 50, 50 };
        }
        auto& npc = data.mon_npc[std::size_t(row)];
        npc.root = "monsters";
        npc.code = name;
        npc.base_w = "hth";
        npc.id = name;
        npc.shape = UnitShape::monster(type.size, false, false, false);
        for (const char* mode : { "NU", "WL", "A1", "A2", "S1", "S2", "S3", "S4" }) {
            GameData::AnimTiming timing;
            timing.directions = 8;
            timing.frames = 10;
            timing.speed = 256;
            timing.action = 5;
            std::string key = npc.root + "/" + npc.code + "/" + mode + "/" + npc.base_w;
            data.npc_timings[key] = std::move(timing);
        }
    }
    return fixture;
}

Foe player_foe(int id, int x, int y, int size, int max_damage) {
    Foe foe;
    foe.id = id;
    foe.x = centre(x);
    foe.y = centre(y);
    foe.size = size;
    foe.threat = 14;
    foe.alive = true;
    foe.life_pct = 100;
    foe.pick.max_damage = max_damage;
    return foe;
}

}  // namespace

int main(int argc, char** argv) try {
    d2d::test::TestData fixture = rows();
    auto& data = fixture.data;
    Level level;
    level.id = d2d::rules::level_ids::kChaosSanctuary;
    level.ds1 = d2d::ds1::Map(kCells, kCells, 1, 1);
    level.walk.assign(std::size_t(kWidth) * std::size_t(kWidth), 0);
    level.rooms.push_back(d2d::drlg::Outdoor::RoomSeed{ .x = 0, .y = 0, .width = kCells, .height = kCells });
    for (int x = 0; x < kWidth; ++x) level.walk[std::size_t(kScreenY) * std::size_t(kWidth) + std::size_t(x)] = 0x04;
    const Crowd crowd;

    // One case through the real monster_update: the class (2 / 1 / 0), or the pick kept (1) / the neutral taken
    // (0) with `fallback`; -1 for a malformed line or a search that picked neither.
    const auto run_case = [&](const std::string& line, bool baal, Kind kind, bool fallback, int& id) -> int {
        std::istringstream fields(line);
        int boss_x = 0, boss_y = 0, unit_x = 0, unit_y = 0, size = 0, walk = 0, range = 0, walls = 0;
        using d2d::test::read_in;
        if (!read_in(fields, id, 0, 1 << 30) || !read_in(fields, boss_x, 0, 63) || !read_in(fields, boss_y, 0, 63)
            || !read_in(fields, unit_x, 0, 63) || !read_in(fields, unit_y, 0, 63) || !read_in(fields, size, 1, 3)
            || !read_in(fields, walk, 0, 1 << 30) || !read_in(fields, range, 0, 8) || !read_in(fields, walls, 0, 4096)) {
            id = -1;
            return -1;
        }
        for (int y = 0; y < 64; ++y)
            for (int x = 0; x < 64; ++x) level.walk[std::size_t(y) * std::size_t(kWidth) + std::size_t(x)] = 0;
        // Bounded so a malformed line can't run the loop away or write off the 64 x 64 corner the cases use.
        for (int k = 0; k < walls; ++k) {
            int x = 0, y = 0, word = 0;
            if (!read_in(fields, x, 0, 63) || !read_in(fields, y, 0, 63) || !read_in(fields, word, 0, 65535)) { id = -1; return -1; }
            level.walk[std::size_t(y) * std::size_t(kWidth) + std::size_t(x)] = std::uint16_t(word);
        }
        if (fallback)   // walled in a step off on every side (walk only, mask 1): no path to anyone
            for (int y = boss_y - 2; y <= boss_y + 2; ++y)
                for (int x = boss_x - 2; x <= boss_x + 2; ++x)
                    if (x != boss_x || y != boss_y) level.walk[std::size_t(y) * std::size_t(kWidth) + std::size_t(x)] |= 0x01;
        const int boss_row = baal ? kBaalRow : kDiabloRow;
        data.monsters.types[std::size_t(boss_row)].melee_rng = range;
        const bool tentacle = kind == Kind::tentacle || kind == Kind::tentacle_head;
        const int unit_row = kind == Kind::tentacle ? kTentacleRow : kind == Kind::tentacle_head ? kHeadRow : kGoodRow;
        const int unit_size = kind == Kind::player ? 2 : size;
        data.monsters.types[std::size_t(unit_row)].size = unit_size;
        data.mon_npc[std::size_t(unit_row)].shape = UnitShape::monster(unit_size, false, false, false);

        const auto picked = [&](int reference_damage) {
            d2d::rules::Rng spawn{ 0x42 };
            d2d::rules::Rng rng{ 13 };
            std::vector<Missile> shots;
            std::vector<Monster> pack;
            pack.reserve(3);
            auto& boss = pack.emplace_back(make_monster(data, boss_row, centre(boss_x), centre(boss_y), spawn, 0));
            boss.id = 1;
            boss.difficulty = 0;
            boss.next_act = kNow;
            std::vector<Foe> foes;
            // A good monster (list 8) at the case's spot, of the case's row.
            const auto good_foe = [&](int foe_id) {
                auto& unit = pack.emplace_back(make_monster(data, unit_row, centre(unit_x), centre(unit_y), spawn, 0));
                unit.id = 2;
                unit.align = 2;
                unit.mode = "NU";
                Foe foe = player_foe(foe_id, unit_x, unit_y, unit_size, 0);
                foe.threat = 10;
                foe.monster = &pack.back();
                return foe;
            };
            if (fallback) {   // the best (a player, or a tentacle behind a far player who scores 1), the neutral 3 off
                if (tentacle) {
                    foes.push_back(player_foe(99, boss_x, kReferenceY, 2, 0));
                    foes.push_back(good_foe(100));
                } else {
                    foes.push_back(player_foe(100, unit_x, unit_y, 2, 0));
                }
                auto& neutral = pack.emplace_back(make_monster(data, kNeutralRow, centre(boss_x - 3), centre(boss_y), spawn, 0));
                neutral.id = 3;
                neutral.align = 1;
                neutral.mode = "NU";
                Foe foe;
                foe.id = 101;
                foe.x = centre(boss_x - 3);
                foe.y = centre(boss_y);
                foe.size = 2;
                foe.threat = 10;
                foe.alive = true;
                foe.life_pct = 100;
                foe.monster = &pack.back();
                foes.push_back(std::move(foe));
            } else {
                foes.push_back(player_foe(100, boss_x, kReferenceY, 2, reference_damage));
                Foe foe = player_foe(101, unit_x, unit_y, unit_size, 0);
                if (kind == Kind::pet) {
                    foe.pet = true;
                    foe.threat = 10;
                } else if (kind != Kind::player) {
                    foe = good_foe(101);
                }
                foes.push_back(std::move(foe));
            }
            // His target by a skill (FUN_005dd610): the first player, so the chooser is asked whoever the search sees.
            pack[0].set_kind = 1;
            pack[0].set_id = foes[0].id;
            static_cast<void>(monster_update(data, level, pack[0], foes, rng, kNow, 0.04f, crowd, shots, pack));   // the pick is read off `searched`
            return pack[0].searched;
        };
        if (fallback) {
            const int searched = picked(0), best = tentacle ? 1 : 0;
            return searched == best ? 1 : searched == best + 1 ? 0 : -1;
        }
        // 22 beats the reference's 19; 17 beats only its 10; 1 beats neither.
        const int high = picked(420), low = picked(220);
        if (high < 0 || low < 0) return -1;
        return high == 1 ? 2 : low == 1 ? 1 : 0;
    };

    if (argc > 2 && std::string_view(argv[1]) == "--chooser-reach") {
        bool baal = false;
        Kind kind = Kind::good;
        for (int arg = 3; arg < argc; ++arg) {
            const std::string_view flag = argv[arg];
            if (flag == "--baal") baal = true;
            else if (flag == "--player") kind = Kind::player;
            else if (flag == "--pet") kind = Kind::pet;
            else if (flag == "--tentacle") kind = Kind::tentacle;
            else if (flag == "--tentacle-head") kind = Kind::tentacle_head;
            else { std::fprintf(stderr, "chooser-reach: unknown flag %s\n", argv[arg]); return 1; }
        }
        std::ifstream cases(argv[2]);
        if (!cases) { std::fprintf(stderr, "chooser-reach: cannot open %s\n", argv[2]); return 1; }
        std::string line;
        while (std::getline(cases, line)) {
            int id = 0;
            const int answer = run_case(line, baal, kind, false, id);
            if (id < 0) { std::fprintf(stderr, "chooser-reach: malformed line %s\n", line.c_str()); continue; }
            std::printf("%d %d\n", id, answer);
        }
        return 0;
    }
    if (argc > 1) { std::fprintf(stderr, "usage: test_boss_chooser_reach [--chooser-reach CASES [--baal] [--player | --pet | --tentacle | --tentacle-head]]\n"); return 1; }
    for (const auto& pin : kPins) {
        int id = 0;
        const int answer = run_case(pin.line, pin.baal, pin.kind, pin.fallback, id);
        if (answer != pin.answer) {
            std::fprintf(stderr, "pin %d: %d (game.exe %d)\n", id, answer, pin.answer);
            return 1;
        }
    }
    std::puts("OK: Diablo's and Baal's choosers call a unit in reach where game.exe's do (FUN_00622c40, extra 0)");
    return 0;
} catch (const std::exception& error) {
    std::printf("test_boss_chooser_reach: %s\n", error.what());
    return 1;
}
