"""Offline ARM emulation test for the rebuilt no_area_move plugin.

Loads the built ELF into Unicorn (ARM mode), binds the four Forge imports to
small ARM stubs, runs forge_onLoad and forge_onInit, then calls the compiled
area_check_detour with fake player memory.  This tests the compiled plugin
code, not a C re-implementation.
"""
import pathlib
import struct
import sys

from keystone import Ks, KS_ARCH_ARM, KS_MODE_ARM
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_MODE_LITTLE_ENDIAN, UC_PROT_ALL
from unicorn.arm_const import (
    UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
    UC_ARM_REG_SP, UC_ARM_REG_LR,
)

ROOT = pathlib.Path(__file__).resolve().parent
ELF = ROOT / "build" / "no_area_move.elf"

PLUGIN_BASE = 0x10000000
MAIN_BASE = 0x40000000
PLAYER = 0x50000000
STACK = 0x60000000
STACK_TOP = 0x60008000
SENTINEL = 0x6001F000
RECORD = 0x70000000
PARAMS = 0x70001000
STAGE = 0x60010000          # fake sStage (inside the mapped STACK region)
GC = RECORD + 0x2800        # fake sGameControl object

# RECORD layout
REC_HOOKS = 0x00
REC_LOG_CALLS = 0x10
REC_INPUT_MASK = 0x14
REC_INPUT_LAST = 0x18
REC_HOOK_TARGET = 0x80
REC_HOOK_DETOUR = 0x84
REC_HOOK_ORIGCELL = 0x88
REC_HOOK_ORIGSTUB = 0x8C
REC_ORIG_CALLS = 0x104
REC_ORIG_ARG0 = 0x108
REC_ORIG_RETVAL = 0x10C
REC_ORIG_TRIGGER = 0x110    # 1 = the fake original reports "inside an exit trigger"

STUB_MAIN = PLUGIN_BASE + 0x8000
STUB_HOOK = PLUGIN_BASE + 0x8040
STUB_LOG = PLUGIN_BASE + 0x8100
STUB_INPUT = PLUGIN_BASE + 0x8140
STUB_ORIG_AREA = PLUGIN_BASE + 0x9000

AREA_FN = MAIN_BASE + 0x50005C
LOCAL_PLAYER_FN = MAIN_BASE + 0x276278
SPLAYER_AT = MAIN_BASE + 0x1885B58

ks = Ks(KS_ARCH_ARM, KS_MODE_ARM)


def asm(code: str, address: int) -> bytes:
    encoding, _ = ks.asm(code, address)
    data = bytes(encoding)
    assert data, code
    return data


def cstr(buf: bytes, off: int) -> str:
    return buf[off:buf.index(b"\0", off)].decode("latin1")


def sections(elf: bytes):
    e_shoff = struct.unpack_from("<I", elf, 0x20)[0]
    e_shentsize = struct.unpack_from("<H", elf, 0x2E)[0]
    e_shnum = struct.unpack_from("<H", elf, 0x30)[0]
    e_shstrndx = struct.unpack_from("<H", elf, 0x32)[0]
    sh = [struct.unpack_from("<10I", elf, e_shoff + i * e_shentsize) for i in range(e_shnum)]
    names = {cstr(elf, sh[e_shstrndx][4] + s[0]): s for s in sh}
    return sh, names


def symbols(elf: bytes):
    sh, names = sections(elf)
    s = names[".symtab"]
    strtab = sh[s[6]][4]
    result = {}
    for j in range(1, s[5] // 16):
        st_name, st_value, st_size, st_info, st_other, st_shndx = struct.unpack_from(
            "<IIIBBH", elf, s[4] + j * 16)
        result[cstr(elf, strtab + st_name)] = st_value
    return result


def dynamic_imports(elf: bytes):
    sh, names = sections(elf)
    ds = names[".dynsym"]
    dstr = sh[ds[6]][4]
    dynsym = []
    for j in range(ds[5] // 16):
        st_name, st_value, st_size, st_info, st_other, st_shndx = struct.unpack_from(
            "<IIIBBH", elf, ds[4] + j * 16)
        dynsym.append(cstr(elf, dstr + st_name))
    rel = names[".rel.plt"]
    out = {}
    for j in range(rel[5] // 8):
        offset, info = struct.unpack_from("<II", elf, rel[4] + j * 8)
        out[offset] = dynsym[info >> 8]
    return out


def load_elf_segments(elf: bytes):
    hdr = struct.unpack_from("<16sHHIIIIIHHHHHH", elf)
    assert hdr[2] == 40, "not ARM ELF"
    segments = []
    for index in range(hdr[10]):
        offset = hdr[5] + index * hdr[9]
        kind, start, address, _, stored, mapped, flags, _ = struct.unpack_from("<8I", elf, offset)
        if kind == 1:
            segments.append((address, start, stored, mapped, flags))
    return segments


def call(mu, entry: int, a0: int = 0, a1: int = 0):
    mu.reg_write(UC_ARM_REG_SP, STACK_TOP)
    mu.reg_write(UC_ARM_REG_LR, SENTINEL)
    mu.reg_write(UC_ARM_REG_R0, a0)
    mu.reg_write(UC_ARM_REG_R1, a1)
    mu.reg_write(UC_ARM_REG_R2, 0)
    mu.reg_write(UC_ARM_REG_R3, 0)
    mu.mem_write(STACK_TOP, struct.pack("<I", 0))
    mu.emu_start(entry, SENTINEL, count=300000)
    return mu.reg_read(UC_ARM_REG_R0) & 0xFFFFFFFF


def make_env(prologue: int = 0xE92D4FF0):
    elf = ELF.read_bytes()
    sym = symbols(elf)
    mu = Uc(UC_ARCH_ARM, UC_MODE_ARM | UC_MODE_LITTLE_ENDIAN)
    mu.mem_map(PLUGIN_BASE, 0x10000, UC_PROT_ALL)
    # Main image needs to cover the sPlayer pointer at main+0x1885B58 and
    # the engine system pointer at main+0x2126764.
    mu.mem_map(MAIN_BASE, 0x2400000, UC_PROT_ALL)
    mu.mem_map(PLAYER, 0x10000, UC_PROT_ALL)
    mu.mem_map(STACK, 0x20000, UC_PROT_ALL)
    mu.mem_map(RECORD, 0x4000, UC_PROT_ALL)

    for address, start, stored, mapped, flags in load_elf_segments(elf):
        mu.mem_write(PLUGIN_BASE + address, elf[start:start + stored])

    def lo(x):
        return f"#{x & 0xFFFF:#x}"

    def hi(x):
        return f"#{(x >> 16) & 0xFFFF:#x}"

    # Fake main text: hooked function prologue and local-player helper.
    mu.mem_write(AREA_FN, struct.pack("<I", prologue))
    mu.mem_write(SPLAYER_AT, struct.pack("<I", 0x12345678))
    mu.mem_write(LOCAL_PLAYER_FN, asm(
        f"movw r0, {lo(PLAYER)}\n"
        f"movt r0, {hi(PLAYER)}\n"
        "bx lr", LOCAL_PLAYER_FN))

    # forge_mem_getMainTextAddr
    mu.mem_write(STUB_MAIN, asm(
        f"movw r0, {lo(MAIN_BASE)}\n"
        f"movt r0, {hi(MAIN_BASE)}\n"
        "bx lr", STUB_MAIN))

    # Fake original checkAreaMove: count calls, record argument, return a
    # distinctive value so the test can verify pass-through.  When
    # REC_ORIG_TRIGGER is set it behaves like a trigger hit: sets stage+0x1a4
    # bit 2 and writes gc+0x4a/0x51 (so the plugin's probe undo can be tested).
    hit_code = asm(
        f"movw r2, {lo(RECORD)}\n"
        f"movt r2, {hi(RECORD)}\n"
        "ldr r3, [r2, #0x110]\n"
        "cmp r3, #0\n"
        "beq fail\n"
        "ldr r1, [r0, #0x1a4]\n"
        "orr r1, r1, #2\n"
        "str r1, [r0, #0x1a4]\n"
        f"movw r3, {lo(GC)}\n"
        f"movt r3, {hi(GC)}\n"
        "mov r1, #7\n"
        "strb r1, [r3, #0x4a]\n"
        "mov r1, #9\n"
        "strb r1, [r3, #0x51]\n"
        "ldr r3, [r2, #0x104]\n"
        "add r3, r3, #1\n"
        "str r3, [r2, #0x104]\n"
        "str r0, [r2, #0x108]\n"
        "ldr r0, [r2, #0x10c]\n"
        "bx lr\n"
        "fail:\n"
        "mov r0, #0\n"
        "bx lr", STUB_ORIG_AREA)
    mu.mem_write(STUB_ORIG_AREA, hit_code)

    # forge_hook_create(out=Hook*, target, detour, original**)
    mu.mem_write(STUB_HOOK, asm(
        "push {r4, r5, r6, r7, lr}\n"
        "mov r4, r0\n"
        "mov r5, r1\n"
        "mov r6, r2\n"
        "mov r7, r3\n"
        f"movw r12, {lo(RECORD)}\n"
        f"movt r12, {hi(RECORD)}\n"
        "ldr r0, [r12, #0]\n"
        "add r1, r0, #1\n"
        "str r1, [r12, #0]\n"
        "str r5, [r12, #0x80]\n"
        "str r6, [r12, #0x84]\n"
        "str r7, [r12, #0x88]\n"
        f"movw r2, {lo(STUB_ORIG_AREA)}\n"
        f"movt r2, {hi(STUB_ORIG_AREA)}\n"
        "str r2, [r7]\n"
        "str r2, [r12, #0x8c]\n"
        "str r5, [r4, #0]\n"
        "str r6, [r4, #4]\n"
        "str r2, [r4, #8]\n"
        "pop {r4, r5, r6, r7, pc}", STUB_HOOK))

    # forge_log: count calls
    mu.mem_write(STUB_LOG, asm(
        f"movw r2, {lo(RECORD)}\n"
        f"movt r2, {hi(RECORD)}\n"
        "ldr r3, [r2, #0x10]\n"
        "add r3, r3, #1\n"
        "str r3, [r2, #0x10]\n"
        "bx lr", STUB_LOG))

    # forge_input_isDown(index): return 1 if that bit is in REC_INPUT_MASK.
    mu.mem_write(STUB_INPUT, asm(
        f"movw r2, {lo(RECORD)}\n"
        f"movt r2, {hi(RECORD)}\n"
        "str r0, [r2, #0x18]\n"
        "ldr r3, [r2, #0x14]\n"
        "mov r1, #1\n"
        "and r0, r3, r1, lsl r0\n"
        "cmp r0, #0\n"
        "movne r0, #1\n"
        "moveq r0, #0\n"
        "bx lr", STUB_INPUT))

    for offset, name in dynamic_imports(elf).items():
        stub = {
            "forge_mem_getMainTextAddr": STUB_MAIN,
            "forge_hook_create": STUB_HOOK,
            "forge_log": STUB_LOG,
            "forge_input_isDown": STUB_INPUT,
        }[name]
        mu.mem_write(PLUGIN_BASE + offset, struct.pack("<I", stub))
    # Engine system object: main+0x2126764 -> system pointer; its +0x68 is the
    # frame step f32 in 60 fps frames (1.0 at 60 fps here).
    mu.mem_write(MAIN_BASE + 0x2126764, struct.pack("<I", RECORD + 0x2000))
    mu.mem_write(RECORD + 0x2000 + 0x68, struct.pack("<I", 0x3F800000))
    # sGameControl pointer global at main_text + 0x188CA48 (runtime 0x1a8ca48)
    mu.mem_write(MAIN_BASE + 0x188CA48, struct.pack("<I", GC))
    return mu, sym, elf


def main() -> int:
    mu, sym, elf = make_env()
    checks = []

    def check(name, ok, detail=""):
        checks.append(ok)
        print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""))

    def r32(addr):
        return struct.unpack("<I", mu.mem_read(addr, 4))[0]

    # Dynamic imports must stay minimal and match the Forge 2.0 ABI.
    imports = sorted(dynamic_imports(elf).values())
    check("exactly four Forge imports",
          imports == ["forge_hook_create", "forge_input_isDown",
                      "forge_log", "forge_mem_getMainTextAddr"], str(imports))

    # ---- forge_onLoad ----
    mu.mem_write(PARAMS, bytes(128))
    call(mu, PLUGIN_BASE + sym["forge_onLoad"], PARAMS)
    major, minor, patch = struct.unpack_from("<HHH", mu.mem_read(PARAMS, 6))
    raw = bytes(mu.mem_read(PARAMS + 6, 64))
    name = raw.split(b"\0", 1)[0].decode()
    check("forge_onLoad loader version 2.0.10 (Forge 2.0.0 compatible)",
          (major, minor, patch) == (2, 0, 10),
          f"{major}.{minor}.{patch}")
    check("forge_onLoad name", name == "No Area Move (climb/jump natural + manual A)", name)

    # ---- forge_onInit ----
    call(mu, PLUGIN_BASE + sym["forge_onInit"])
    check("one hook created", r32(RECORD + REC_HOOKS) == 1,
          str(r32(RECORD + REC_HOOKS)))
    check("hook target is main+0x50005C", r32(RECORD + REC_HOOK_TARGET) == AREA_FN,
          hex(r32(RECORD + REC_HOOK_TARGET)))
    check("hook detour is compiled area_check_detour",
          r32(RECORD + REC_HOOK_DETOUR) == PLUGIN_BASE + sym["area_check_detour"],
          hex(r32(RECORD + REC_HOOK_DETOUR)))
    check("original pointer stored", r32(RECORD + REC_HOOK_ORIGSTUB) == STUB_ORIG_AREA and
          r32(PLUGIN_BASE + sym["orig_area_check"]) == STUB_ORIG_AREA)
    check("one installation log", r32(RECORD + REC_LOG_CALLS) == 1,
          str(r32(RECORD + REC_LOG_CALLS)))

    detour = PLUGIN_BASE + sym["area_check_detour"]
    mu.mem_write(RECORD + REC_ORIG_RETVAL, struct.pack("<I", 0x5A5A5A5A))

    def set_player(group: int, act: int, drawn: int, hp: int, physics: int = 0,
                   category: int = 0):
        mu.mem_write(PLAYER, bytes(0x4000))
        mu.mem_write(PLAYER + 0x2506, struct.pack("<H", group))
        mu.mem_write(PLAYER + 0x250A, struct.pack("<H", act))
        mu.mem_write(PLAYER + 0x2505, struct.pack("<B", physics))
        mu.mem_write(PLAYER + 0x32B4, struct.pack("<I", category))
        mu.mem_write(PLAYER + 0x114C, struct.pack("<B", drawn))
        mu.mem_write(PLAYER + 0x13D6, struct.pack("<h", hp))

    def set_input(mask: int):
        mu.mem_write(RECORD + REC_INPUT_MASK, struct.pack("<I", mask))

    def orig_calls():
        return r32(RECORD + REC_ORIG_CALLS)

    def reset_stuck():
        mu.mem_write(PLUGIN_BASE + sym["stuck_time"], bytes(4))
        mu.mem_write(PLUGIN_BASE + sym["a_prev_down"], bytes(4))

    def set_step(bits: int):
        mu.mem_write(RECORD + 0x2000 + 0x68, struct.pack("<I", bits))

    def set_trigger(on: bool):
        mu.mem_write(RECORD + REC_ORIG_TRIGGER, struct.pack("<I", 1 if on else 0))

    def reset_stage():
        mu.mem_write(STAGE, bytes(0x200))
        mu.mem_write(GC + 0x49, bytes(1))
        mu.mem_write(GC + 0x4A, bytes(1))
        mu.mem_write(GC + 0x51, bytes(1))

    def transitioned() -> int:
        return 1 if (r32(STAGE + 0x1A4) & 2) else 0

    def run(group: int, act: int, drawn: int, hp: int, mask: int,
            physics: int = 0, trigger: bool = True, category: int = 0,
            prev_a: bool = False):
        reset_stuck()
        if prev_a:
            mu.mem_write(PLUGIN_BASE + sym["a_prev_down"], struct.pack("<I", 1))
        reset_stage()
        set_trigger(trigger)
        set_player(group, act, drawn, hp, physics, category)
        set_input(mask)
        ret = call(mu, detour, STAGE)
        return ret, transitioned()

    def run_many(group: int, act: int, drawn: int, hp: int, mask: int, frames: int,
                 reset: bool = True, physics: int = 0, trigger: bool = True,
                 reset_stage_flag: bool = True, category: int = 0):
        if reset:
            reset_stuck()
        if reset_stage_flag:
            reset_stage()
        set_trigger(trigger)
        set_player(group, act, drawn, hp, physics, category)
        set_input(mask)
        allowed_at = 0
        for i in range(1, frames + 1):
            call(mu, detour, STAGE)
            if allowed_at == 0 and transitioned():
                allowed_at = i
        return allowed_at, transitioned()

    A_BTN = 1 << 0  # Switch Npad A button bit

    # ---- plain blocked state first (logs the first block) ----
    ret, calls = run(1, 0, 0, 100, 0)
    check("sheathed ground idle without A blocked", ret == 0 and calls == 0)
    check("block log emitted once", r32(RECORD + REC_LOG_CALLS) == 2,
          str(r32(RECORD + REC_LOG_CALLS)))

    # ---- the reported bug: knocked-down actions must never open the gate ----
    ret, calls = run(0x40, 0x19, 0, 100, 0)   # 25 is in the old crouch_acts list
    check("group 0x40 act 0x19 (old crouch-list collision) blocked",
          ret == 0 and calls == 0, f"ret={ret:#x} calls={calls}")
    ret, calls = run(0x40, 0x1F, 0, 100, 0)   # 31
    check("group 0x40 act 0x1f blocked", ret == 0 and calls == 0)
    ret, calls = run(0x40, 0x20, 0, 100, 0)   # 32
    check("group 0x40 act 0x20 blocked", ret == 0 and calls == 0)
    ret, calls = run(0x40, 0x08, 0, 100, 0)   # same act number as climb 0x08
    check("group 0x40 act 0x08 (climb-number collision) blocked",
          ret == 0 and calls == 0)
    ret, calls = run(0x40, 0x19, 0, 100, A_BTN)
    check("knocked down + sheathed + A press still blocked", ret == 0 and calls == 0)
    ret, calls = run(0x40, 0x19, 0, 100, A_BTN)
    check("hit-block log emitted once", r32(RECORD + REC_LOG_CALLS) == 3,
          str(r32(RECORD + REC_LOG_CALLS)))

    # ---- stuck knock/fall actions inside an exit trigger: blocked until 1.0 s (60 frames @60fps) ----
    allowed_at, total = run_many(0x40, 0x19, 0, 100, 0, 59)
    check("0x40:0x19 in trigger blocked for 59 frames (0.98 s)",
          allowed_at == 0 and total == 0, f"at={allowed_at} total={total}")
    allowed_at, total = run_many(0x40, 0x19, 0, 100, 0, 60)
    check("0x40:0x19 in trigger allowed on frame 60 (1.0 s stuck)",
          allowed_at == 60 and total == 1, f"at={allowed_at} total={total}")
    allowed_at, total = run_many(0x40, 0x24, 1, 100, 0, 59)
    check("0x40:0x24 (observed stuck act) blocked for 59 frames",
          allowed_at == 0 and total == 0)
    allowed_at, total = run_many(0x40, 0x24, 1, 100, 0, 60)
    check("0x40:0x24 allowed on frame 60",
          allowed_at == 60 and total == 1, f"at={allowed_at} total={total}")

    # the 1 s timer only starts when touching the exit trigger, not at the hit
    a1, t1 = run_many(0x40, 0x24, 1, 100, 0, 150, trigger=False)
    check("suspect state away from trigger: blocked 150 frames, timer 0",
          a1 == 0 and t1 == 0 and r32(PLUGIN_BASE + sym["stuck_time"]) == 0)
    a2, t2 = run_many(0x40, 0x24, 1, 100, 0, 59, trigger=True, reset=False,
                      reset_stage_flag=False)
    check("after touching trigger: first 59 frames still blocked",
          a2 == 0 and t2 == 0)
    a3, t3 = run_many(0x40, 0x24, 1, 100, 0, 1, trigger=True, reset=False,
                      reset_stage_flag=False)
    check("allowed on the 60th frame inside the trigger (1 s)",
          a3 == 1 and t3 == 1, f"at={a3}")

    # cross-act accumulation within the knock/fall family (inside trigger)
    reset_stuck()
    reset_stage()
    a1, t1 = run_many(0x40, 0x21, 0, 100, 0, 40, reset=False, reset_stage_flag=False)
    a2, t2 = run_many(0x40, 0x24, 0, 100, 0, 20, reset=False, reset_stage_flag=False)
    check("knock/fall time accumulates across acts (allowed at overall frame 60)",
          a1 == 0 and t1 == 0 and a2 == 20 and t2 == 1, f"a1={a1} a2={a2}")

    # leaving the trigger resets the timer
    reset_stuck()
    reset_stage()
    a1, t1 = run_many(0x40, 0x24, 0, 100, 0, 40, reset=False, reset_stage_flag=False)
    a2, t2 = run_many(0x40, 0x24, 0, 100, 0, 1, reset=False, reset_stage_flag=False,
                      trigger=False)
    check("leaving trigger clears stuck_time",
          r32(PLUGIN_BASE + sym["stuck_time"]) == 0)
    a3, t3 = run_many(0x40, 0x24, 0, 100, 0, 30, reset=False, reset_stage_flag=False)
    check("re-entering trigger restarts timer (40+leave+30 stays blocked)",
          a1 == 0 and t1 == 0 and a2 == 0 and t2 == 0 and a3 == 0 and t3 == 0)

    # normal knocked-flying in a corner stays blocked during the 1 s grace
    allowed_at, total = run_many(0x40, 0x24, 1, 100, 0, 30, physics=2)
    check("knocked flying (0x40:0x24 physics=2) blocked for 30 frames",
          allowed_at == 0 and total == 0)
    allowed_at, total = run_many(0x40, 0x24, 1, 100, A_BTN, 59, physics=2)
    check("knocked flying + A held 59 frames stays blocked (no A escape)",
          allowed_at == 0 and total == 0)
    allowed_at, total = run_many(0x40, 0x24, 1, 100, A_BTN, 60, physics=2)
    check("knocked flying + A held: only timeout at frame 60 allows",
          allowed_at == 60 and total == 1, f"at={allowed_at}")

    allowed_at, total = run_many(0x10, 0x3F, 1, 100, 0, 30, physics=2)
    check("group 0x10 act 0x3f airborne blocked for 30 frames (normal knock/land)",
          allowed_at == 0 and total == 0)
    allowed_at, total = run_many(0x10, 0x3F, 1, 100, 0, 60, physics=2)
    check("group 0x10 act 0x3f airborne stuck in trigger -> allowed at frame 60",
          allowed_at == 60 and total == 1, f"at={allowed_at} total={total}")
    allowed_at, total = run_many(0x40, 0x24, 1, 100, 0, 60, physics=2)
    check("0x40:0x24 airborne stuck -> allowed at frame 60",
          allowed_at == 60 and total == 1, f"at={allowed_at} total={total}")

    # landed / normal states never use the timeout
    allowed_at, total = run_many(0x40, 0x23, 0, 100, 0, 200)
    check("0x40:0x23 (not knock/fall family, physics=0) blocked for 200 frames",
          allowed_at == 0 and total == 0)
    allowed_at, total = run_many(0x40, 0x19, 0, 0, 0, 200)
    check("dead in 0x40:0x19 never allowed", allowed_at == 0 and total == 0)
    allowed_at, total = run_many(0x10, 0x3F, 1, 100, 0, 200, physics=0)
    check("group 0x10 act 0x3f landed (physics=0) blocked for 200 frames",
          allowed_at == 0 and total == 0)
    allowed_at, total = run_many(1, 0, 0, 100, 0, 200, physics=0)
    check("group 1 ground idle blocked for 200 frames", allowed_at == 0 and total == 0)

    # leaving the suspect state resets the timer
    reset_stuck()
    reset_stage()
    a1, t1 = run_many(0x40, 0x24, 0, 100, 0, 40, reset=False, reset_stage_flag=False)
    a2, t2 = run_many(1, 0, 0, 100, 0, 1, reset=False, reset_stage_flag=False)
    check("leaving suspect state clears stuck_time",
          r32(PLUGIN_BASE + sym["stuck_time"]) == 0)
    a3, t3 = run_many(0x40, 0x24, 0, 100, 0, 20, reset=False, reset_stage_flag=False)
    check("leaving knock/fall action resets timer (40+leave+20 stays blocked)",
          a1 == 0 and t1 == 0 and a2 == 0 and a3 == 0 and t3 == 0)

    # landing resets an airborne timer
    reset_stuck()
    reset_stage()
    a1, t1 = run_many(0x10, 0x3F, 1, 100, 0, 40, physics=2, reset=False,
                      reset_stage_flag=False)
    a2, t2 = run_many(0x10, 0x3F, 1, 100, 0, 1, physics=0, reset=False,
                      reset_stage_flag=False)
    a3, t3 = run_many(0x10, 0x3F, 1, 100, 0, 20, physics=2, reset=False,
                      reset_stage_flag=False)
    check("landing resets airborne timer (40+land+20 stays blocked)",
          a1 == 0 and t1 == 0 and a2 == 0 and a3 == 0 and t3 == 0)

    # 120 fps and 30 fps give the same 1 s in real game time
    set_step(0x3F000000)  # 0.5 frame/update (120 fps)
    allowed_at, total = run_many(0x10, 0x3F, 1, 100, 0, 119, physics=2)
    check("120 fps: still blocked at 119 updates", allowed_at == 0 and total == 0)
    allowed_at, total = run_many(0x10, 0x3F, 1, 100, 0, 120, physics=2)
    check("120 fps: allowed at update 120 (1 s)", allowed_at == 120 and total == 1,
          f"at={allowed_at}")
    set_step(0x40000000)  # 2.0 frames/update (30 fps)
    allowed_at, total = run_many(0x10, 0x3F, 1, 100, 0, 29, physics=2)
    check("30 fps: still blocked at 29 updates", allowed_at == 0 and total == 0)
    allowed_at, total = run_many(0x10, 0x3F, 1, 100, 0, 30, physics=2)
    check("30 fps: allowed at update 30 (1 s)", allowed_at == 30 and total == 1,
          f"at={allowed_at}")
    set_step(0x3F800000)  # back to 1.0 (60 fps)
    # invalid step falls back to 1.0 per call
    set_step(0x00000000)
    allowed_at, total = run_many(0x10, 0x3F, 1, 100, 0, 60, physics=2)
    check("invalid step 0 falls back to 60 fps (allowed at 60)",
          allowed_at == 60 and total == 1, f"at={allowed_at}")
    set_step(0x3F800000)

    # ---- other airborne states follow the same 1 s stuck rule inside trigger ----
    allowed_at, total = run_many(0x20, 0, 1, 100, 0, 30, physics=2)
    check("group 0x20 airborne blocked for 30 frames", allowed_at == 0 and total == 0)
    allowed_at, total = run_many(0x20, 0, 1, 100, 0, 60, physics=2)
    check("group 0x20 airborne stuck allowed at frame 60",
          allowed_at == 60 and total == 1)
    allowed_at, total = run_many(0x20, 0, 1, 100, 0, 200, physics=0)
    check("group 0x20 on the ground stays blocked", allowed_at == 0 and total == 0)
    allowed_at, total = run_many(1, 0, 0, 100, 0, 60, physics=2)
    check("group 1 falling stuck allowed at frame 60",
          allowed_at == 60 and total == 1)
    allowed_at, total = run_many(0x10, 0x3F, 1, 100, 0, 60, physics=1)
    check("physics=1 non-zero follows same rule", allowed_at == 60 and total == 1)
    allowed_at, total = run_many(0x10, 0x3F, 1, 0, 0, 200, physics=2)
    check("group 0x10 airborne while dead blocked", allowed_at == 0 and total == 0)
    for g in (0x100, 0x200, 0x4000):
        allowed_at, total = run_many(g, 0, 0, 100, 0, 200, physics=2)
        check(f"group {g:#x} with physics=2 blocked", allowed_at == 0 and total == 0)

    # ---- old "crouch" list actually contains the roll acts: must be blocked ----
    ret, calls = run(1, 23, 0, 100, 0)
    check("group 1 act 23 (roll start) blocked without A",
          ret == 0 and calls == 0)
    ret, calls = run(1, 24, 0, 100, 0)
    check("group 1 act 24 (roll) blocked without A",
          ret == 0 and calls == 0)
    ret, calls = run(2, 6, 0, 100, 0)
    check("run after a roll blocked (no latch)",
          ret == 0 and calls == 0)
    ret, calls = run(1, 25, 0, 100, 0)
    check("old crouch-list act 25 blocked",
          ret == 0 and calls == 0)

    # ---- restored natural climbing / jumping (no A) ----
    ret, calls = run(1, 0x08, 0, 100, 0)
    check("group 1 climb act 0x08 allows original without A",
          ret == 0x5A5A5A5A and calls == 1)
    ret, calls = run(1, 0x8C, 0, 100, 0)
    check("group 1 climb act 0x8c allows original without A",
          ret == 0x5A5A5A5A and calls == 1)
    ret, calls = run(1, 0x1E, 0, 100, 0)
    check("group 1 climb act 0x1e allows original without A",
          ret == 0x5A5A5A5A and calls == 1)
    ret, calls = run(1, 0x23, 0, 100, 0)
    check("group 1 climb act 0x23 allows original without A",
          ret == 0x5A5A5A5A and calls == 1)
    ret, calls = run(1, 810, 0, 100, 0)
    check("unlisted group 1 act 810 stays blocked",
          ret == 0 and calls == 0)
    ret, calls = run(4, 0, 0, 100, 0)
    check("jump/air group 4 allows original without A",
          ret == 0x5A5A5A5A and calls == 1)
    ret, calls = run(4, 2, 0, 100, 0)
    check("jump/air group 4 act 2 allows original without A",
          ret == 0x5A5A5A5A and calls == 1)

    # climbing must never be delayed by the stuck timer, even if physics looks airborne
    ret, calls = run(1, 0x08, 0, 100, 0, physics=2)
    check("climb act 0x08 with physics=2 still immediate (1 frame)",
          ret == 0x5A5A5A5A and calls == 1)
    check("climb does not accumulate stuck timer",
          r32(PLUGIN_BASE + sym["stuck_time"]) == 0)
    allowed_at, total = run_many(1, 0x1E, 0, 100, 0, 10, physics=2)
    check("climb jump act 0x1e physics=2: allowed on frame 1, stuck_time 0",
          allowed_at == 1 and total == 1 and
          r32(PLUGIN_BASE + sym["stuck_time"]) == 0,
          f"at={allowed_at} stuck={r32(PLUGIN_BASE + sym['stuck_time'])}")
    ret, calls = run(1, 0x8C, 0, 100, 0, physics=2, trigger=False)
    check("climb away from trigger: original called once, no transition, no timer",
          ret == 0 and calls == 0 and
          r32(PLUGIN_BASE + sym["stuck_time"]) == 0)
    ret, calls = run(4, 0, 0, 100, 0, physics=2)
    check("group 4 jump/air with physics=2 immediate",
          ret == 0x5A5A5A5A and calls == 1)

    # ---- manual gate preconditions ----
    ret, calls = run(1, 0, 1, 100, A_BTN)
    check("weapon drawn + single-frame A blocked", ret == 0 and calls == 0)
    ret, calls = run(1, 0, 0, 0, A_BTN)
    check("dead/fainted + A blocked", ret == 0 and calls == 0)
    ret, calls = run(1, 0, 0, 100, 1 << 8)
    check("ZL instead of A blocked", ret == 0 and calls == 0)
    ret, calls = run(1, 0, 0, 100, 1 << 6)
    check("L alone no longer triggers", ret == 0 and calls == 0)
    ret, calls = run(0x100, 0, 0, 100, A_BTN)
    check("group 0x100 + A blocked", ret == 0 and calls == 0)
    ret, calls = run(0x200, 0, 0, 100, A_BTN)
    check("group 0x200 + A blocked", ret == 0 and calls == 0)
    ret, calls = run(1, 0, 0, 100, A_BTN, prev_a=True)
    check("held A (no new press) does not trigger", ret == 0 and calls == 0)
    ret, calls = run(1, 0x70, 0, 100, A_BTN)
    check("group 1 act 0x70 interaction pose + A blocked", ret == 0 and calls == 0)
    ret, calls = run(1, 0x55, 0, 100, A_BTN)
    check("group 1 act 0x55 medicine pose + A blocked", ret == 0 and calls == 0)

    # ---- carving / gathering targets: A must go to the game, not area move ----
    for cat_name, cat in (("gather/carve target", 1), ("supply box", 5),
                          ("deposit box", 9), ("NPC", 13), ("carrier", 17)):
        ret, calls = run(1, 0, 0, 100, A_BTN, category=cat)
        check(f"{cat_name} (category {cat}) + A blocked", ret == 0 and calls == 0)
    ret, calls = run(2, 2, 0, 100, A_BTN, category=1)
    check("running beside a carve target + A blocked", ret == 0 and calls == 0)
    ret, calls = run(1, 0, 1, 100, A_BTN, category=1)
    check("weapon drawn + carve target + A blocked", ret == 0 and calls == 0)

    # ---- manual sheathed + A allows the original check ----
    ret, calls = run(1, 0, 0, 100, A_BTN)
    check("sheathed standing + A allows original and preserves arg/return",
          ret == 0x5A5A5A5A and calls == 1 and r32(RECORD + REC_ORIG_ARG0) == STAGE,
          f"ret={ret:#x} calls={calls} arg={r32(RECORD + REC_ORIG_ARG0):#x}")
    ret, calls = run(2, 1, 0, 100, A_BTN)
    check("sheathed running (group 2) + A allows original",
          ret == 0x5A5A5A5A and calls == 1)
    ret, calls = run(1, 7, 0, 100, A_BTN)
    check("sheathed group 1 walk (act 7) + A allows original",
          ret == 0x5A5A5A5A and calls == 1)

    # ---- no item-wheel allowance: weapon drawn + A held stays blocked ----
    reset_stuck()
    reset_stage()
    set_trigger(True)
    set_player(1, 0, 1, 100)
    set_input(A_BTN)
    before = orig_calls()
    for _ in range(30):
        call(mu, detour, STAGE)
    check("weapon drawn + 30 frames of A still blocked (no item-wheel allowance)",
          orig_calls() == before and transitioned() == 0)

    logs_now = r32(RECORD + REC_LOG_CALLS)
    check("each allow reason logs once (total 7 logs)",
          logs_now == 7, str(logs_now))

    # ---- no local player: block, no crash ----
    mu.mem_write(SPLAYER_AT, struct.pack("<I", 0))
    set_input(A_BTN)
    before = orig_calls()
    ret = call(mu, detour, 0x55)
    check("missing local player returns 0 without calling original",
          ret == 0 and orig_calls() == before)

    # ---- bad prologue: no hook installed ----
    mu2, sym2, _ = make_env(prologue=0xDEADBEEF)
    call(mu2, PLUGIN_BASE + sym2["forge_onInit"])
    bad_hooks = struct.unpack("<I", mu2.mem_read(RECORD, 4))[0]
    bad_orig = struct.unpack("<I", mu2.mem_read(PLUGIN_BASE + sym2["orig_area_check"], 4))[0]
    check("bad prologue installs no hook", bad_hooks == 0 and bad_orig == 0,
          f"hooks={bad_hooks} orig={bad_orig:#x}")

    print(f"\n{sum(checks)}/{len(checks)} checks passed")
    return 0 if all(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
