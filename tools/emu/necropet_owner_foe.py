# SPDX-License-Identifier: GPL-3.0-or-later
"""Which foe does NecroPet's think go for? game.exe 1.14d's FUN_005e4830 with both its target searches run for real.

The d2d side is tests/game/test_necropet_owner_foe.cpp (`--owner-foe`: the real Fight::pets_turn running
necropet_turn, then the foe the pet swung at or walked at). A case is
`id seed px py ox oy outdoor force nfoes [x y size threat]... nwalls [x y word]...` (subtiles in a 64 x 64 room):
NecroPet (SizeX 2, MeleeRng 0, its seed `seed` with 666 above it) at (px, py), its owner (a player, walking) at
(ox, oy), `nfoes` monsters of SizeX `size` and MonStats threat `threat`, then wall subtiles with their collision
words; `outdoor` 1 when the room needs no sight (FUN_0061aa40), `force` 1 when the AI control's flag 0x40 is set
(a walk at a foe found no path last time: the next search needs sight). The room's list runs newest first, the
last monster at its head, as d2d's rules::room_order takes units of one stamp. The line printed is `id k`: the pet swung
at (FUN_005ddf90(4, foe)) or walked at (FUN_005ded40(foe, 7)) foe k (0 the first), or -1 for anything else (a stand,
a wander, a follow).

    python3 necropet_owner_foe.py gen N SEED > cases.tsv
    python3 necropet_owner_foe.py game cases.tsv > game.tsv
    test_necropet_owner_foe --owner-foe cases.tsv | grep -E '^[0-9]+ -?[0-9]+$' > d2d.tsv
    python3 necropet_owner_foe.py compare game.tsv d2d.tsv        # `N cases, M differ`
    python3 necropet_owner_foe.py --mutation-check cases.tsv       # 5 mutants caught

NecroPet's think searches twice. First round its OWNER: ebx = FUN_0058f0d0(pet) (0x5e4847), then
FUN_005dd7f0(game, owner; ctx, ...) at 0x5e492a (dropped when its +0xc4 bit 30 is set). A player's alignment is 2
(the player init FUN_005348c0, 0x534956), so FUN_005dd7f0 takes mode 5 (FUN_005dd0b0 at 0x5ddb8b) round the owner,
and FUN_005dd510 never takes a player's secondary (0x5dd51a), so only a foe of threat 2 or more counts. That call
also clears the AI control's flag 0x40 (0x5dd831) before the pet's own search. Then round the PET:
FUN_005dde50(game, pet; ctx, &dist, &melee, 0x18) at 0x5e495d. The pet's own foe is kept when it is 6 or nearer
(0x5e4969); else the owner's foe when FUN_005dc380(pet, it) < 0x24 (0x5e4984); else none (0x5e4974). Then
FUN_005dc640 must find a clear line to it (0x5e4997), and the melee flag stays the pet's own search's (0x5e49de).

What runs for real: FUN_005e4830, FUN_005dd7f0 (both calls), FUN_005dde50, FUN_005dd610, FUN_005dd0b0 mode 5
(FUN_005dcf70, FUN_005dca70, FUN_00619790, FUN_005541b0, FUN_005dc920 threat from a small MonStats table,
FUN_005dc380), FUN_005dd510, FUN_00622aa0's lines over the room's collision words (sight, mask 4), FUN_00622c40,
FUN_00641530, FUN_005dc640 (mask 0x805), FUN_0045c390 and the pet's seed. Hooked (inputs and effects, not the
claim): FUN_0058f0d0 (the pet's owner), FUN_00620bb0 (the one room), FUN_0061aa40 (outdoor), FUN_0061ab00 (not
town), FUN_006259b0 (alignment: the owner and the pet 2, the monsters 0), FUN_00554200 (enemies: the monsters),
FUN_00620510 (sizes: a player's 2), FUN_00622870 (MeleeRng 0), FUN_0061b130 (the area), FUN_00649970 (the
pathfinder of FUN_005dd510's test: a path is always found, as d2d has it), FUN_005e45d0 (follow or fight: 0, fight;
the owner walks, so d2d's PetFollow::decide fights too whenever there is a foe), FUN_005e3ea0 (a follow),
FUN_005df400 (a wander), FUN_005de080 (a stand), FUN_005de190 (the pace), FUN_005ddf90 (the swing) and
FUN_005ded40 (the walk at the foe: it sets off).
"""
import random
import sys

from unicorn.x86_const import UC_X86_REG_ECX

from emu import Emu
from player_reach import lines_of

THINK, SEARCH = 0x5E4830, 0x5DD7F0
TABLES = 0x744304                 # +0xa78 MonStats / +0xa80 count
RECORD = 0x1A8
W = H = 64
PET_CLASS, FOE_CLASS, PET_SIZE, PLAYER_SIZE = 0x121, 0x10, 2, 2   # 0x121 claygolem; foe k is class 0x10 + k
FOES = 6
OWNER_ID, PET_ID = 1, 2
SEED_HIGH = 666                   # d2d's Rng{seed}: low the seed, high 666
MUTATIONS = (                     # (patches, what they do)
    (((0x5E496D, b"\xeb"),), "the pet's own foe kept at any distance within 0x18 (0x5e496d jle -> jmp)"),
    (((0x5E498A, b"\xeb"),), "the owner's foe never taken (0x5e498a jge -> jmp)"),
    (((0x5E4926, b"\x8b\xd6"),), "the first search round the pet, not the owner (0x5e4926 mov edx, ebx -> mov edx, esi)"),
    (((0x5DD51F, b"\x6a\x01\x58\xc9\x90"),), "FUN_005dd510 takes a player searcher's secondary (0x5dd51f returns 1)"),
    (((0x5DD83D, b"\x90\x90\x90\x90"),), "the owner's search leaves flag 0x40 for the pet's (0x5dd83d store dropped)"),
)
GUARDS = (
    (0x5E4926, b"\x8b\xd3\x8b\xcf\xe8"),                           # mov edx, ebx; mov ecx, edi; call FUN_005dd7f0
    (0x5E4969, b"\x83\x7d\xec\x06\x7e\x23"),                       # cmp [ebp-0x14], 6; jle 0x5e4992
    (0x5E4984, b"\x83\xf8\x24\x89\x45\xec\x7d\x06"),               # cmp eax, 0x24; mov [ebp-0x14], eax; jge 0x5e4992
    (0x5DD83D, b"\x66\x89\x46\x08"),                           # mov [esi+8], ax: flag 0x40 cleared
    (0x5DD51A, b"\x83\x3f\x00\x75\x08\x33\xc0\x8b\xe5\x5d"),   # cmp [edi], 0; jne 0x5dd527; xor eax, eax; mov esp, ebp; pop ebp
)


def gen(n, seed):
    """`n` random cases: the pet, its owner within 14, 1..4 foes round either, walls of word 4 (sight and lines only)."""
    rng = random.Random(seed)
    out, cid = [], 0
    for _ in range(n):
        px, py = rng.randrange(22, 42), rng.randrange(22, 42)
        ox, oy = px + rng.randrange(-14, 15), py + rng.randrange(-14, 15)
        taken = {(px, py), (ox, oy)}
        foes = []
        for _k in range(rng.choice((1, 2, 2, 3, 4))):
            cx, cy = rng.choice(((px, py), (ox, oy)))
            spread = rng.choice((4, 8, 14, 24))
            for _try in range(20):
                fx, fy = cx + rng.randrange(-spread, spread + 1), cy + rng.randrange(-spread, spread + 1)
                if 1 <= fx < W - 1 and 1 <= fy < H - 1 and (fx, fy) not in taken:
                    break
            else:
                continue
            taken.add((fx, fy))
            foes.append((fx, fy, rng.choice((1, 2, 2, 3)), rng.choice((0, 1, 2, 10, 10, 10))))
        walls = []
        for _w in range(rng.choice((0, 0, 0, 2, 4, 8))):
            wx, wy = rng.randrange(1, W - 1), rng.randrange(1, H - 1)
            if (wx, wy) not in taken:
                walls.append((wx, wy))
        walls = list(dict.fromkeys(walls))
        fields = [cid, rng.getrandbits(32), px, py, ox, oy, int(rng.random() < 0.5), int(rng.random() < 0.3), len(foes)]
        for foe in foes:
            fields += foe
        fields.append(len(walls))
        for wx, wy in walls:
            fields += (wx, wy, 4)
        out.append(" ".join(str(value) for value in fields))
        cid += 1
    print("\n".join(out))


def parse(line):
    """A case line's numbers; None for a blank line, exit on a malformed one."""
    words = line.split()
    if not words:
        return None
    try:
        fields = [int(word) for word in words]
    except ValueError:
        sys.exit(f"bad case: {line.strip()}")
    if len(fields) < 10 or not 0 <= fields[8] <= 4:
        sys.exit(f"bad case: {line.strip()}")
    nfoes = fields[8]
    at = 9 + 4 * nfoes
    if len(fields) <= at or len(fields) != at + 1 + 3 * fields[at]:
        sys.exit(f"bad case: {line.strip()}")
    spots = fields[2:6] + [v for k in range(nfoes) for v in fields[9 + 4 * k:11 + 4 * k]] + fields[at + 1::3] + fields[at + 2::3]
    sizes = [fields[11 + 4 * k] for k in range(nfoes)]
    threats = [fields[12 + 4 * k] for k in range(nfoes)]
    if (not all(0 <= v < W for v in spots) or not all(1 <= s <= 3 for s in sizes) or not all(0 <= t <= 255 for t in threats)
            or fields[6] not in (0, 1) or fields[7] not in (0, 1) or not 0 <= fields[1] < 1 << 32):
        sys.exit(f"bad case: {line.strip()}")
    return fields


class Rig:
    """NecroPet, its owner and up to six monsters in one room over a collision grid; its think, patched if asked."""

    def __init__(self, patches=()):
        """Load game.exe, apply the patches, build the units and tables and hook the callees."""
        self.e = e = Emu()
        if not patches and any(e.read(at, len(want)) != want for at, want in GUARDS):
            raise SystemExit("necropet_owner_foe: FUN_005e4830's foe choice or FUN_005dd510's player test isn't where expected")
        for at, data in patches:
            e.mu.mem_write(at, data)
            e.mu.ctl_remove_cache(at, at + len(data))
        rows = 0x300
        table = e.alloc(0xC00)
        self.monstats = e.alloc(rows * RECORD)
        e.w32(TABLES, table)
        e.w32(table + 0xA78, self.monstats)
        e.w32(table + 0xA80, rows)
        for row in range(rows):
            e.w32(self.monstats + row * RECORD, row << 16)
        self.words = e.alloc(W * H * 2)
        coll = e.alloc(0x40)
        e.w32(coll + 8, W)
        e.w32(coll + 0x20, self.words)
        self.room = e.alloc(0x100)
        e.w32(self.room + 0x20, coll)
        for off, value in ((0x4C, 0), (0x50, 0), (0x54, W), (0x58, H)):
            e.w32(self.room + off, value)
        near = e.alloc(0x10)
        e.w32(near, self.room)
        e.w32(self.room, near)                                  # FUN_00619790: the near rooms, just itself
        e.w32(self.room + 0x24, 1)
        e.w32(self.room + 0x78, 1)                              # a room FUN_005dcf70 walks
        self.game = e.alloc(0x2000)
        self.ctx = e.alloc(0x40)                                # the pet's AI control: +8 its flags
        self.param = e.alloc(0x40)                              # the think's word: [0] the control, +0x1c a MonStats row
        e.w32(self.param, self.ctx)
        e.w32(self.param + 0x1C, self.monstats + PET_CLASS * RECORD)
        self.owner = self.unit(0, 0, OWNER_ID, 2)               # a player, walking (mode 2)
        self.pet = self.unit(1, PET_CLASS, PET_ID, 1)           # NU
        self.pet_data = e.alloc(0x60)                           # monster data: +0x38 no skill-set target, +0x50 no spawn
        e.w32(self.pet + 0x14, self.pet_data)
        self.foes = [self.unit(1, FOE_CLASS + k, 100 + k, 1) for k in range(FOES)]
        for foe in self.foes:
            e.w32(foe + 0x14, e.alloc(0x60))
        self.cur = {"sizes": {}, "foes": (), "acted": None, "calls": []}
        cur = self.cur

        def size_of(engine):
            unit = engine.arg(0)
            if unit == self.pet:
                return PET_SIZE
            return cur["sizes"].get(unit, PLAYER_SIZE)

        def act(what):
            def record(engine):
                cur["calls"].append(what)
                if what == "swing":
                    cur["acted"] = engine.arg(1)
                elif what == "walk":
                    cur["acted"] = engine.arg(0)
                return 1 if what in ("walk", "follow") else 0
            return record

        e.hook(0x58F0D0, lambda engine: self.owner if engine.mu.reg_read(UC_X86_REG_ECX) == self.pet else 0, 0)
        e.hook(0x620BB0, lambda _e: self.room, 1)
        e.hook(0x61AA40, lambda _e: cur["outdoor"], 1)
        e.hook(0x61AB00, lambda _e: 0, 1)
        e.hook(0x6259B0, lambda engine: 0 if engine.arg(0) in cur["foes"] else 2, 1)
        e.hook(0x554200, lambda engine: int(engine.arg(0) in cur["foes"]), 1)
        e.hook(0x620510, size_of, 1)
        e.hook(0x622870, lambda _e: 0, 1)
        e.hook(0x61B130, lambda _e: 0, 3)
        e.hook(0x649970, lambda _e: 0, 3)
        e.hook(0x5E45D0, lambda _e: 0, 6)
        e.hook(0x5E3EA0, act("follow"), 5)
        e.hook(0x5DF400, act("wander"), 2)
        e.hook(0x5DE080, act("stand"), 1)
        e.hook(0x5DE190, lambda _e: 0, 2)
        e.hook(0x5DDF90, act("swing"), 2)
        e.hook(0x5DED40, act("walk"), 2)

    def unit(self, kind, klass, uid, mode):
        """A unit with its path (+0x2c: the spot at +0 / +4, +0x1c the room, +0x28 a path's point count, +0x30 it)."""
        e = self.e
        unit, path = e.alloc(0x200), e.alloc(0x100)
        e.w32(unit, kind)
        e.w32(unit + 4, klass)
        e.w32(unit + 0xC, uid)
        e.w32(unit + 0x10, mode)
        e.w32(unit + 0x2C, path)
        e.w32(unit + 0xC4, 4)                                   # targetable
        e.w32(path + 0x1C, self.room)
        e.w32(path + 0x28, 1)                                   # FUN_00648780: a path (FUN_005dd510's test)
        e.w32(path + 0x30, unit)
        return unit

    def place(self, unit, x, y):
        self.e.w32(self.e.r32(unit + 0x2C), (x << 16) | 0x8000)
        self.e.w32(self.e.r32(unit + 0x2C) + 4, (y << 16) | 0x8000)

    def run(self, fields):
        """The foe the think swung or walked at (its index in the case), or -1."""
        e, cur = self.e, self.cur
        seed, px, py, ox, oy, outdoor, force, nfoes = fields[1:9]
        at = 9 + 4 * nfoes
        grid = bytearray(W * H * 2)
        for k in range(fields[at]):
            x, y, word = fields[at + 1 + 3 * k:at + 4 + 3 * k]
            grid[(y * W + x) * 2:(y * W + x) * 2 + 2] = word.to_bytes(2, "little")
        e.mu.mem_write(self.words, bytes(grid))
        self.place(self.pet, px, py)
        self.place(self.owner, ox, oy)
        foes = self.foes[:nfoes]
        sizes = {}
        for k, foe in enumerate(foes):
            x, y, size, threat = fields[9 + 4 * k:13 + 4 * k]
            self.place(foe, x, y)
            sizes[foe] = size
            e.mu.mem_write(self.monstats + (FOE_CLASS + k) * RECORD + 0x4E, bytes([threat]))
        units = [*reversed(foes), self.pet, self.owner]         # the room's list, head first (+0x74, next +0xe8): the newest first
        for unit, after in zip(units, units[1:] + [0]):
            e.w32(unit + 0xE8, after)
        e.w32(self.room + 0x74, units[0])
        e.w32(self.ctx + 8, 0x40 if force else 0)
        e.w32(self.pet + 0x20, seed)
        e.w32(self.pet + 0x24, SEED_HIGH)
        cur.update(sizes=sizes, foes=tuple(foes), outdoor=outdoor, acted=None, calls=[])
        e.call(THINK, self.param, ecx=self.game, edx=self.pet, require_return=True)
        if len(cur["calls"]) != 1:
            raise RuntimeError(f"the think's effects: {cur['calls']}")
        return foes.index(cur["acted"]) if cur["acted"] in foes else -1


def game(path, patches=()):
    """Each case's answer as a list of (id, foe index or -1)."""
    rig, answers = Rig(patches), []
    for line in lines_of(path):
        fields = parse(line)
        if fields is None:
            continue
        answers.append((fields[0], rig.run(fields)))
    return answers


def mutation_check(path):
    """game.exe on the cases, then each mutant, which must answer some case differently."""
    stock = game(path)
    acted = sum(answer >= 0 for _, answer in stock)
    if not stock or acted == 0 or acted == len(stock):
        sys.exit(f"mismatch: {len(stock)} cases, {acted} at a foe")
    print(f"ok: {len(stock)} cases, {acted} at a foe")
    for patches, what in MUTATIONS:
        if game(path, patches) == stock:
            sys.exit(f"not caught: {what}")
        print(f"caught: {what}")


def compare(game_path, d2d_path):
    """`N cases, M differ`; exit 1 when any differ, on an empty or unequal file, a malformed line or ids out of step."""
    def rows(path):
        out = []
        for number, line in enumerate(lines_of(path), 1):
            words = line.split()
            if len(words) != 2 or not words[0].isdigit() or not words[1].lstrip("-").isdigit():
                sys.exit(f"{path}:{number}: malformed line {line.strip()!r}")
            out.append((int(words[0]), int(words[1])))
        return out
    left, right = rows(game_path), rows(d2d_path)
    if not left or len(left) != len(right):
        sys.exit(f"empty or unequal files: {len(left)} and {len(right)} lines")
    if any(a[0] != b[0] for a, b in zip(left, right)):
        sys.exit("ids out of step")
    bad = sum(a[1] != b[1] for a, b in zip(left, right))
    print(f"{len(left)} cases, {bad} differ")
    return 1 if bad else 0


USAGE = "usage: necropet_owner_foe.py gen N SEED | game CASES | --mutation-check CASES | compare GAME D2D"


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) == 3 and args[0] == "gen" and all(v.isdigit() for v in args[1:]):
        gen(int(args[1]), int(args[2]))
    elif len(args) == 2 and args[0] == "game":
        for case_id, answer in game(args[1]):
            print(case_id, answer)
    elif len(args) == 2 and args[0] == "--mutation-check":
        mutation_check(args[1])
    elif len(args) == 3 and args[0] == "compare":
        sys.exit(compare(args[1], args[2]))
    else:
        sys.exit(USAGE)
