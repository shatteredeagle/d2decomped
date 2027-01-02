// SPDX-License-Identifier: GPL-3.0-or-later
// test-links: game
// Which foe does NecroPet's think go for? The REAL Fight::pets_turn runs necropet_turn on an open room with
// missile walls, the pet's owner walking near it and up to four monsters. game.exe's think (FUN_005e4830)
// searches twice: round the owner (FUN_005dd7f0 at 0x5e492a, mode 5, its primary only) and round the pet
// (FUN_005dde50 at 0x5e495d, within 0x18); it keeps its own foe 6 or nearer, else takes the owner's under 0x24
// of the pet (0x5e4969..0x5e498f) (tools/emu/necropet_owner_foe.py).
// Made-up rows: runs without the MPQs.
//
// `--owner-foe CASES` prints, per case `id seed px py ox oy outdoor force nfoes [x y size threat]... nwalls
// [x y word]...` (subtiles: the pet at (px, py) on seed `seed`, its owner at (ox, oy), each monster of SizeX
// `size` and threat `threat`, `word` the collision word of a wall subtile; `outdoor` 1 a room needing no sight,
// `force` 1 the pet's force_sight, AI flag 0x40), `id k`: the pet swung at or walked at monster k (0 the first),
// -1 anything else. Diff against tools/emu/necropet_owner_foe.py's `game` output.
#include <ai.hpp>
#include <ai/units.hpp>
#include <case_input.hpp>
#include <ds1.hpp>
#include <fight.hpp>
#include <gamedata.hpp>
#include <level.hpp>
#include <merc.hpp>
#include <monsters.hpp>
#include <rules.hpp>
#include <test_data.hpp>
#include <world.hpp>

#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <exception>
#include <fstream>
#include <sstream>
#include <string>
#include <string_view>

using namespace d2d::game;

namespace {

constexpr int kPetRow = 0, kFoeRow = 1, kFoes = 4;
constexpr int kCells = 40;
constexpr std::uint32_t kNow = 1000 * 40;

// One case as the oracle's files have it, and game.exe's answer (tools/emu/necropet_owner_foe.py, V run).
struct Pin { const char* line; int foe; };
constexpr Pin kPins[] = {
    { "1 99 30 30 32 30 1 0 1 33 30 2 10 0", 0 },                          // its own foe 1 off (the owner's too): that one
    { "2 99 30 30 32 30 1 0 1 38 30 2 10 0", 0 },                          // its own foe 6 off: still its own
    { "17 99 30 30 20 30 1 0 2 38 30 2 10 17 30 2 10 0", 0 },              // 6 off, the owner's another: its own
    { "13 99 30 30 20 30 1 0 2 34 30 2 10 18 30 2 10 0", 0 },              // 2 off, the owner's another: its own
    { "5 99 30 30 20 30 1 0 1 42 30 2 10 0", 0 },                          // 10 off, the owner's the same one: that one
    { "4 99 10 30 20 30 1 0 1 61 30 2 10 0", -1 },                         // out of both searches: none
    { "8 99 10 30 40 30 1 0 1 48 30 1 10 0", -1 },                         // the owner's 0x24 from the pet: none
    { "14 99 30 41 19 27 1 0 1 22 43 2 0 1 25 43 4", 0 },                  // a missile wall, no sight needed: its own
    { "15 99 30 41 19 27 0 0 1 22 43 2 0 1 25 43 4", -1 },                 // the same indoors: out of sight, none
    { "16 99 30 30 20 30 1 0 2 39 30 2 10 17 30 2 10 0", 1 },              // its own 7 off: the owner's
    { "6 99 30 30 20 30 1 0 2 42 30 2 10 16 30 2 10 0", 1 },               // its own 10 off: the owner's
    { "7 99 10 30 40 30 1 0 1 47 30 1 10 0", 0 },                          // the owner's 0x23 from the pet, its own search's out
    { "10 99 30 30 20 30 1 0 1 40 30 2 1 0", -1 },                         // its own 8 off of threat 1: the owner's takes none
    { "12 99 30 41 19 27 1 1 1 22 43 2 0 1 25 43 4", 0 },                  // flag 0x40 goes to the owner's search: no sight
};

// The centre of a subtile, in cells.
float centre(int subtile) { return (float(subtile) + 0.5f) / 5.f; }

// NecroPet (SizeX 2, MeleeRng 0) and the monsters' rows.
d2d::test::TestData rows() {
    d2d::test::TestData fixture;
    auto& data = fixture.data;
    fixture.mon_level(1, 100, 10, 10, 10);
    for (int row = 0; row <= kFoes; ++row) {
        const std::string name = row == kPetRow ? "necropet" : "foe" + std::to_string(row);
        auto& type = fixture.monster(row, name);
        type.size = 2;
        type.can_walk = true;
        type.velocity = 6;
        type.run = 6;
        type.threat = 10;
        auto& npc = data.mon_npc[std::size_t(row)];
        npc.id = name;
        npc.hc_idx = row == kPetRow ? 0x121 : 0x10 + row - kFoeRow;
        npc.size_x = npc.size_y = 2;
        npc.shape = UnitShape::monster(2, false, false, false);
    }
    auto& pet = data.monsters.types[std::size_t(kPetRow)];
    pet.ai_name = "NecroPet";
    pet.melee_rng = 0;
    for (auto& per_difficulty : pet.diff) per_difficulty.aidel = 5;
    data.prest_outdoors = { false };                                   // LvlPrest def 0: a preset room that needs sight
    return fixture;
}

}  // namespace

int main(int argc, char** argv) try {
    d2d::test::TestData fixture = rows();
    auto& data = fixture.data;
    Level level;
    level.id = 2;
    level.ds1 = d2d::ds1::Map(kCells, kCells, 1, 1);
    level.walk.assign(std::size_t(kCells * 5 * kCells * 5), 0);
    level.rooms.push_back({ .x = 0, .y = 0, .width = kCells, .height = kCells });
    const int width = kCells * 5;
    World world(&data, -1, -1);
    world.level = &level;
    world.fight.mon_level = &level;
    auto& owner = *world.actor;
    auto& fight = world.fight;

    // One case: the foe the pet went for (its index), -1 none; id -1 for a malformed line.
    const auto run_case = [&](const std::string& line, int& id) -> int {
        std::istringstream fields(line);
        using d2d::test::read_in;
        long long seed = 0;
        int pet_x = 0, pet_y = 0, owner_x = 0, owner_y = 0, outdoor = 0, force = 0, foes = 0;
        if (!read_in(fields, id, 0, 1 << 30) || !read_in(fields, seed, 0LL, 0xffffffffLL) || !read_in(fields, pet_x, 0, 63)
            || !read_in(fields, pet_y, 0, 63) || !read_in(fields, owner_x, 0, 63) || !read_in(fields, owner_y, 0, 63)
            || !read_in(fields, outdoor, 0, 1) || !read_in(fields, force, 0, 1) || !read_in(fields, foes, 0, kFoes)) {
            id = -1;
            return -1;
        }
        fight.monsters.clear();
        for (int k = 0; k < foes; ++k) {
            int x = 0, y = 0, size = 0, threat = 0;
            if (!read_in(fields, x, 0, 63) || !read_in(fields, y, 0, 63) || !read_in(fields, size, 1, 3) || !read_in(fields, threat, 0, 255)) {
                id = -1;
                return -1;
            }
            const int row = kFoeRow + k;
            auto& foe_type = data.monsters.types[std::size_t(row)];
            foe_type.size = size;
            foe_type.threat = threat;
            data.mon_npc[std::size_t(row)].size_x = data.mon_npc[std::size_t(row)].size_y = size;
            auto& foe = fight.monsters.emplace_back();
            foe.id = 10 + k;
            foe.type = row;
            foe.mode = "NU";
            foe.hit_points = foe.stats.hit_points = 1000000;
            foe.killable = true;
            foe.unit.x = centre(x);
            foe.unit.y = centre(y);
            foe.unit.shape = data.mon_npc[std::size_t(row)].shape;
        }
        int walls = 0;
        if (!read_in(fields, walls, 0, 4096)) { id = -1; return -1; }
        for (int y = 0; y < 64; ++y)
            for (int x = 0; x < 64; ++x) level.walk[std::size_t(y) * std::size_t(width) + std::size_t(x)] = 0;
        // Bounded so a malformed line can't run the loop away or write off the 64 x 64 corner the cases use.
        for (int k = 0; k < walls; ++k) {
            int x = 0, y = 0, word = 0;
            if (!read_in(fields, x, 0, 63) || !read_in(fields, y, 0, 63) || !read_in(fields, word, 0, 65535)) { id = -1; return -1; }
            level.walk[std::size_t(y) * std::size_t(width) + std::size_t(x)] = std::uint16_t(word);
        }
        level.rooms.front().kind = outdoor != 0 ? 1 : 2;                // a plain room, or preset def 0 (not Outdoors)
        fight.heroes = { &owner };
        owner.pets.clear();
        auto& pet = owner.pets.emplace_back();
        pet.where = &level;
        auto& monster = pet.monster;
        monster.id = 3;
        monster.type = kPetRow;
        monster.npc = data.mon_npc[std::size_t(kPetRow)];
        monster.hit_points = monster.stats.hit_points = 500;
        monster.seed = d2d::rules::Rng{ std::uint32_t(seed) };
        monster.force_sight = force != 0;
        monster.unit.x = centre(pet_x);
        monster.unit.y = centre(pet_y);
        monster.unit.shape = data.mon_npc[std::size_t(kPetRow)].shape;
        set_mode(data, monster, "NU", 0);
        monster.next_act = 0;
        owner.player.x = centre(owner_x);                                 // walking: PetFollow::decide fights when there's a foe
        owner.player.y = centre(owner_y);
        owner.player.goal_x = owner.target_x = owner.player.x;
        owner.player.goal_y = owner.target_y = owner.player.y;
        owner.owner_mode = d2d::rules::kPlayerWalk;
        fight.pets_turn(kNow, 0.04f, Crowd{}, false);
        if (pet.target < 0 || pet.target >= foes) return -1;
        return monster.mode == "A1" || pet.chase ? pet.target : -1;
    };

    if (argc > 2 && std::string_view(argv[1]) == "--owner-foe") {
        if (argc > 3) { std::fprintf(stderr, "owner-foe: unknown option %s\n", argv[3]); return 1; }
        std::ifstream cases(argv[2]);
        if (!cases) { std::fprintf(stderr, "owner-foe: cannot open %s\n", argv[2]); return 1; }
        std::string line;
        while (std::getline(cases, line)) {
            int id = 0;
            const int foe = run_case(line, id);
            if (id < 0) { std::fprintf(stderr, "owner-foe: no answer for %s\n", line.c_str()); continue; }
            std::printf("%d %d\n", id, foe);
        }
        return 0;
    }
    if (argc > 1) { std::fprintf(stderr, "usage: test_necropet_owner_foe [--owner-foe CASES]\n"); return 1; }
    for (const auto& pin : kPins) {
        int id = 0;
        const int foe = run_case(pin.line, id);
        if (foe != pin.foe) {
            std::fprintf(stderr, "pin %d: foe %d (game.exe %d)\n", id, foe, pin.foe);
            return 1;
        }
    }
    std::puts("OK: NecroPet goes for its own foe 6 or nearer, else its owner's (FUN_005e4830 0x5e4969..0x5e498f)");
    return 0;
} catch (const std::exception& error) {
    std::printf("test_necropet_owner_foe: %s\n", error.what());
    return 1;
}
