# SPDX-License-Identifier: GPL-3.0-or-later
"""Is a unit in Diablo's or Baal's reach as their target score asks? game.exe 1.14d's FUN_005e8530 / FUN_005fbb00 on a wall map.

The d2d side is tests/game/test_boss_chooser_reach.cpp (`--chooser-reach`: the real monster_update, the search
and Act4Ai::eval_chooser). The cases are tools/emu/player_reach.py's (`id px py mx my msize mwalk range nwalls
x y word ...`, subtiles): here the boss (MonStats2 SizeX 3, as diablo, baalcrab and baalclone) at (px, py), the
unit it scores at (mx, my) of SizeX `msize` (a player: 2, FUN_00620510), `range` the boss's MeleeRng (3 in all
three rows), then the wall subtiles and their collision words. `mwalk` isn't read.

    python3 player_reach.py gen N SEED > cases.tsv
    python3 boss_chooser_reach.py game cases.tsv [--baal] [--player | --tentacle | --tentacle-head] > game.tsv
    test_boss_chooser_reach --chooser-reach cases.tsv [--baal] [--player | --pet | --tentacle | --tentacle-head] > d2d.tsv
    python3 boss_chooser_reach.py compare game.tsv d2d.tsv          # `N cases, M differ`
    python3 boss_chooser_reach.py --mutation-check cases.tsv [--baal] [--player | --tentacle | --tentacle-head]

Both scores open with FUN_00622c40(boss, unit, 0) (Diablo 0x5e853c..0x5e8545, Baal 0x5fbb0c..0x5fbb14): in
reach, 100; else a clear line (FUN_005dd290: FUN_00622aa0(boss, unit, 4) == 0), 75; else 0 (0x5e8758..0x5e8782,
0x5fbd13..0x5fbd3d); that x 5 goes into the score / 22. With every stat, state and skill 0 and the unit's life
100 % the score is 22, 17 or 1, printed as `id 2` (in reach), `id 1` (a clear line only) or `id 0` (neither).
The choosers' fallback to a neutral unit asks the same FUN_00622c40(boss, best, 0) (Diablo 0x5e9108..0x5e910e
and Baal 0x5fbf93..0x5fbf96: the loop's register, 0 as it ends, is the pushed extra).

What runs for real: FUN_005e8530 or FUN_005fbb00, FUN_00622c40, FUN_00463860 (a small MonStats table: BaseId the
row, threat 10), FUN_00641530 (the unit distance), FUN_005dd290, FUN_00622aa0 -> FUN_00622920 -> FUN_0064e260
(the line over the room's collision words). Hooked (inputs, not the claim): the stats FUN_00625480 (0), the
state FUN_00639df0 (0), the life FUN_00621f20 (100), the hands FUN_00620190 / FUN_006201d0 (none), a unit's room
FUN_00620bb0 (the one room), its size FUN_00620510 and the boss's MeleeRng FUN_00622870. No point (Diablo's word
0, Baal's eax 0): FUN_005dc480 isn't called. `--player` scores a player (type 0); `--tentacle` a monster of
class 0x102 (tentacle1, BaseId 0x102: in reach under MeleeRng + 8, no line asked), `--tentacle-head` one of
class 0x105 (tentaclehead1, the same rule); else a monster of class 0x10 (`--pet` is the same unit: a pet is a
monster to game.exe).
"""
import sys

from emu import Emu
from player_reach import lines_of

DIABLO_SCORE, BAAL_SCORE = 0x5E8530, 0x5FBB00
TABLES = 0x744304                 # +0xa78 MonStats / +0xa80 count
RECORD = 0x1A8
W = H = 64
DIABLO_CLASS, BAAL_CLASS, MONSTER_CLASS, TENTACLE_CLASS, HEAD_CLASS = 0xF3, 0x220, 0x10, 0x102, 0x105
SCORES = {22: 2, 17: 1, 1: 0}     # the score with every other input 0 -> in reach / a clear line / neither
GUARDS = (                        # (address, bytes): the reach call and the line call as read
    (0x5E853C, b"\x6a\x00\x8b\xda\x56\x53\x89\x5d\xe8\xe8\xf6\xa6\x03\x00"),
    (0x5FBB0C, b"\x6a\x00\x8b\xf1\x56\x53\x8b\xf8\xe8\x27\x71\x02\x00"),
    (0x5DD290, b"\x6a\x04\x52\x51\xe8\x07\x58\x04\x00"),
)
MUTATIONS = (                     # (patches, what they do)
    (((0x5E853D, b"\x01"), (0x5FBB0D, b"\x01")), "the scores ask with extra 1"),
    (((0x622CAC, b"\x8d\x5c\x10\x02"),), "FUN_00622c40's reach one wider (range + extra + 2)"),
    (((0x622CD2, b"\x68\x00\x00\x00\x00"),), "the reach's line mask 0 (no wall cuts it)"),
    (((0x5DD291, b"\x00"),), "FUN_005dd290's line mask 0"),
    (((0x622C9F, b"\x90\x90"),), "no tentacle rule (--tentacle / --tentacle-head only)"),
)


class Rig:
    """A boss and one unit in one room over a collision grid; their score, patched if asked."""

    def __init__(self, baal=False, foe="monster", patches=()):
        """Load game.exe, check the bytes read, apply the patches, build the units and tables and hook the callees."""
        self.e = e = Emu()
        for at, data in GUARDS:
            if e.read(at, len(data)) != data:
                raise SystemExit(f"boss_chooser_reach: the bytes at {at:#x} aren't as read in this game.exe")
        for at, data in patches:
            e.mu.mem_write(at, data)
            e.mu.ctl_remove_cache(at, at + len(data))
        self.baal, self.foe_kind = baal, foe
        rows = 0x300
        table = e.alloc(0xC00)
        monstats = e.alloc(rows * RECORD)
        e.w32(TABLES, table)
        e.w32(table + 0xA78, monstats)
        e.w32(table + 0xA80, rows)
        for row in range(rows):
            e.w32(monstats + row * RECORD, row << 16)              # Id 0, BaseId the row (FUN_00463860)
            e.mu.mem_write(monstats + row * RECORD + 0x4E, b"\x0a")   # threat 10: the score's 0x5e87c2 / 0x5fbd7d test passes
        self.words = e.alloc(W * H * 2)
        coll = e.alloc(0x40)
        e.w32(coll + 8, W)
        e.w32(coll + 0x20, self.words)
        self.room = e.alloc(0x100)
        e.w32(self.room + 0x20, coll)
        for off, value in ((0x4C, 0), (0x50, 0), (0x54, W), (0x58, H)):
            e.w32(self.room + off, value)
        self.boss, self.unit = e.alloc(0x200), e.alloc(0x200)
        self.boss_path, self.unit_path = e.alloc(0x100), e.alloc(0x100)
        e.w32(self.boss, 1)
        e.w32(self.boss + 4, BAAL_CLASS if baal else DIABLO_CLASS)
        e.w32(self.boss + 0xC, 1)
        e.w32(self.boss + 0x10, 1)                               # NU
        e.w32(self.unit, 0 if foe == "player" else 1)
        e.w32(self.unit + 4, {"tentacle": TENTACLE_CLASS, "tentacle-head": HEAD_CLASS, "player": 0}.get(foe, MONSTER_CLASS))
        e.w32(self.unit + 0xC, 500)
        e.w32(self.unit + 0x10, 1)
        for unit, path in ((self.boss, self.boss_path), (self.unit, self.unit_path)):
            e.w32(unit + 0x2C, path)
        self.cur = {"size": 2, "range": 3}
        cur = self.cur
        e.hook(0x625480, lambda _e: 0, 3)
        e.hook(0x639DF0, lambda _e: 0, 2)
        e.hook(0x621F20, lambda _e: 100, 1)
        e.hook(0x620190, lambda _e: 0, 1)
        e.hook(0x6201D0, lambda _e: 0, 1)
        e.hook(0x5DC480, self.no_point, 1)
        e.hook(0x620BB0, lambda _e: self.room, 1)
        e.hook(0x620510, lambda engine: 3 if engine.arg(0) == self.boss else 2 if foe == "player" else cur["size"], 1)
        e.hook(0x622870, self.range_of, 1)

    def no_point(self, _engine):
        """FUN_005dc480: the point's distance, never asked with no point."""
        raise RuntimeError("FUN_005dc480 called with no point")

    def range_of(self, engine):
        """FUN_00622870: the boss's MeleeRng; FUN_00622c40 asks it of its first argument only."""
        if engine.arg(0) != self.boss:
            raise RuntimeError("FUN_00622870 asked of the scored unit")
        return self.cur["range"]

    def run(self, fields):
        """2 when the unit is in the boss's reach, 1 with only a clear line, 0 with neither."""
        e, cur = self.e, self.cur
        px, py, mx, my, size, _walk, reach, walls = fields[:8]
        grid = bytearray(W * H * 2)
        for k in range(walls):
            x, y, word = fields[8 + 3 * k:11 + 3 * k]
            grid[(y * W + x) * 2:(y * W + x) * 2 + 2] = word.to_bytes(2, "little")
        e.mu.mem_write(self.words, bytes(grid))
        for path, x, y in ((self.boss_path, px, py), (self.unit_path, mx, my)):
            e.w32(path, (x << 16) | 0x8000)
            e.w32(path + 4, (y << 16) | 0x8000)
        cur.update(size=size, range=reach)
        if self.baal:   # FUN_005fbb00(ecx unit, eax point; boss): Baal's FUN_005fbdd0 0x5fbf5b..0x5fbf61
            score = e.call(BAAL_SCORE, self.boss, ecx=self.unit, require_return=True)
        else:           # FUN_005e8530(edx boss; unit, word): Diablo's FUN_005e8f20 0x5e90cf..0x5e90d9
            score = e.call(DIABLO_SCORE, self.unit, 0, edx=self.boss, require_return=True)
        if score not in SCORES:
            raise RuntimeError(f"score {score}")
        return SCORES[score]


def parse(line):
    """A case line's numbers, in the 64 x 64 grid; None for a blank line, exit on a malformed one."""
    words = line.split()
    if not words:
        return None
    try:
        fields = [int(word) for word in words]
    except ValueError:
        sys.exit(f"bad case: {line.strip()}")
    if len(fields) < 9 or len(fields) != 9 + 3 * fields[8] or not all(0 <= value < W for value in fields[1:5] + fields[9::3] + fields[10::3]):
        sys.exit(f"bad case: {line.strip()}")
    return fields


def game(path, baal=False, foe="monster", patches=()):
    """Each case with game.exe's 2 / 1 / 0; the answers as a list."""
    rig, answers = Rig(baal, foe, patches), []
    for line in lines_of(path):
        fields = parse(line)
        if fields is None:
            continue
        answers.append((fields[0], rig.run(fields[1:])))
    return answers


def compare(game_path, d2d_path):
    """`N cases, M differ`; exit 1 when any differ, on an empty or unequal file, a malformed line or ids out of step."""
    def rows(path):
        out = []
        for number, line in enumerate(lines_of(path), 1):
            fields = line.split()
            if len(fields) != 2 or not fields[0].isdigit() or fields[1] not in ("0", "1", "2"):
                sys.exit(f"{path}:{number}: malformed line {line.strip()!r}")
            out.append((int(fields[0]), int(fields[1])))
        return out
    ours, theirs = rows(game_path), rows(d2d_path)
    if not ours or len(ours) != len(theirs):
        sys.exit(f"empty or unequal files: {len(ours)} and {len(theirs)} lines")
    if any(left[0] != right[0] for left, right in zip(ours, theirs)):
        sys.exit("ids out of step")
    bad = sum(left[1] != right[1] for left, right in zip(ours, theirs))
    print(f"{len(ours)} cases, {bad} differ")
    return 1 if bad else 0


def mutation_check(path, baal, foe):
    """game.exe on the cases, then each mutant, which must answer some case differently (the tentacle one only with a tentacle)."""
    stock = game(path, baal, foe)
    counts = [sum(answer == value for _, answer in stock) for value in (0, 1, 2)]
    if not stock or not counts[2] or counts[2] == len(stock) or (foe not in ("tentacle", "tentacle-head") and not (counts[0] and counts[1])):
        sys.exit(f"mismatch: {len(stock)} cases, {counts} neither / line / reach")
    print(f"ok: {len(stock)} cases, {counts[0]} neither, {counts[1]} a clear line only, {counts[2]} in reach")
    for patches, what in MUTATIONS:
        tentacle_only, tentacle = patches[0][0] == 0x622C9F, foe in ("tentacle", "tentacle-head")
        if tentacle_only != tentacle:
            continue   # a tentacle's reach comes first: the line mutants can't show; the tentacle one shows only there
        try:
            caught = game(path, baal, foe, patches) != stock
        except RuntimeError:
            caught = True
        if not caught:
            sys.exit(f"not caught: {what}")
        print(f"caught: {what}")


KINDS = ("--player", "--pet", "--tentacle", "--tentacle-head")
USAGE = ("usage: boss_chooser_reach.py game CASES [--baal] [--player | --pet | --tentacle | --tentacle-head] | compare GAME D2D"
         " | --mutation-check CASES [--baal] [--player | --pet | --tentacle | --tentacle-head]")


def options(flags):
    """--baal and the unit's kind; exit on anything else."""
    kinds = [flag for flag in flags if flag in KINDS]
    if len(kinds) > 1 or any(flag != "--baal" and flag not in KINDS for flag in flags):
        sys.exit(USAGE)
    kind = kinds[0][2:] if kinds else "monster"
    return "--baal" in flags, "monster" if kind == "pet" else kind


if __name__ == "__main__":
    args = sys.argv[1:]
    if len(args) >= 2 and args[0] == "game":
        for case_id, answer in game(args[1], *options(args[2:])):
            print(case_id, answer)
    elif len(args) == 3 and args[0] == "compare":
        sys.exit(compare(args[1], args[2]))
    elif len(args) >= 2 and args[0] == "--mutation-check":
        mutation_check(args[1], *options(args[2:]))
    else:
        sys.exit(USAGE)
