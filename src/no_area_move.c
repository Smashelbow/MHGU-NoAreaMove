/*
 * no_area_move.c - MHGU 1.4.0 Android Recomp / Forge 2.0 plugin
 *
 * Earliest published source (2026-10-31): Bilibili video
 *   "mhgu防止边缘换区MOD" by 坏実 (BV1XXxr6MEzC).
 * Later GitHub source/release repository (2026-11-14, after that video):
 *   Akumi-xu (GameAku) / MHGU-No-Area-Move
 *   https://github.com/Akumi-xu/MHGU-No-Area-Move
 *   The repository page does not say whether it is the same person as the
 *   Bilibili uploader; this C rewrite is based on that repository's snapshot.
 * C rewrite, fixes and tests: Smashelbow, MHGU-NoAreaMove.
 *
 * The game calls sStage::checkAreaMove (main text offset 0x50005C) every
 * frame.  Its original body walks the current area's AreaMoveData triggers and,
 * when the hunter stands inside one, sets the "request area transition" flag.
 * The original game therefore also changes area while the hunter is lying
 * knocked down at an exit.
 *
 * This plugin detours that function and returns 0 (no transition) for every
 * state except:
 *
 *   - manual: a fresh press of A (Switch Npad bit 0) while the weapon is
 *     sheathed (player+0x114C == 0), the hunter is in a normal standing or
 *     ground movement action (group 1 act 0 idle / act 7 walk, or group 2
 *     movement), and no interactable is in range (player+0x32B4 == 0:
 *     carving/gathering/opening/talking targets set it non-zero, so A is
 *     left to the game there and never overrides carving);
 *   - climbing: group 1 acts seen in device logs (the 19-action climb chain),
 *     always immediate: never subject to the stuck timer below, even if the
 *     physics mode looks airborne during a climb transition;
 *   - jumping/falling: group 4 (the game's jump-down/air actions).
 *   - stuck off a cliff: the hunter remains in a state that normally recovers
 *     quickly, but here persists because the exit transition was refused:
 *       * group 0x40 knock/fall family acts (device logs: 0x40:0x21 and
 *         0x40:0x24) or any 0x40 action while physics mode != 0;
 *       * any other non-group-4 action while physics mode (player+0x2505)
 *         != 0 ("not landed": rise-lance reads it as landed=0 physics=2),
 *         e.g. the weapon-drawn aerial action 0010:003f from the device log.
 *     These states are refused while they are short.  The 1-second timer
 *     only runs while the hunter is actually inside an area-move trigger
 *     ("touching the exit"): the original checkAreaMove is used as a probe
 *     each frame and its three side-effect stores (area/game control bytes
 *     +0x4a, +0x51 and stage+0x1a4) are restored immediately.  Only after
 *     the suspect state has stayed inside the trigger for STUCK_FRAMES of
 *     real game time (summed from the engine's frame step, so 1 s at
 *     30/60/120 fps) is the original function called and the transition
 *     allowed.  The timer resets when the hunter leaves the trigger, lands,
 *     gets up, dies, or changes to a non-suspect state.  This keeps "knocked
 *     flying in a corner" from changing area while a hunter who really fell
 *     off the map cannot stay stuck forever.
 *
 * The old plugin's "crouch" list (23,24,25,27,28,31,32,35,37) is NOT
 * restored: device logs show group 1 acts 23 and 24 are the roll (the moves
 * log `0001:023` then `0001:024` from GAME-ACTIONS.md), and a roll after which the
 * hunter kept running made every run at an edge transition.  Every
 * action-number match here is gated by its action group.  The normal hit /
 * knocked-down / hold states are group 0x40 and are still refused (the old
 * plugin matched crouch act numbers without checking the group, so group
 * 0x40 acts 25/31/32 were mistaken for crouching); A does not open a group
 * 0x40 state.  Death / cart groups 0x100/0x200 and Hunter Arts 0x4000 are
 * refused as well.
 *
 * When a condition matches, the original function runs unchanged, so the game
 * performs its normal fade/load transition.
 */
#include <stdbool.h>
#include <stdint.h>

typedef uint32_t u32;
typedef uint16_t u16;
typedef uint8_t u8;
typedef int16_t s16;

typedef struct {
    uint16_t major, minor, patch;
    char name[64];
} PluginInitParam;

/* Forge 1.x/2.0 hook handle (24 bytes on the guest side). */
typedef struct {
    void *target;
    void *detour;
    void *original;
    void *context;
    void **cell;
    bool has_context;
} Hook;

extern u32 forge_mem_getMainTextAddr(void);
extern Hook forge_hook_create(void *target, void *detour, void **original);
extern void forge_log(int level, const char *fmt, ...);
extern int forge_input_isDown(u32 index);

#define EXPORT __attribute__((visibility("default")))

/* sStage::checkAreaMove, main text offset (main_text + 0x50005C). */
#define TEXT_OFF_AREA_CHECK 0x50005Cu
#define EXPECT_AREA_PROLOGUE 0xE92D4FF0u /* push {r4-r11, lr} */

/* sPlayer singleton pointer in main .data, and the helper that returns the
   local player from it.  Both offsets are main_text-relative. */
#define TEXT_OFF_SPLAYER 0x1885B58u
#define TEXT_OFF_LOCAL_PLAYER 0x276278u
/* Engine system object pointer (global at runtime 0x2326764): its +0x68 is
   the frame step in 60 fps frames (f32; 1.0 at 60 fps, 0.5 at 120, 2.0 at 30).
   Same field movelog/buffcycle/atkstep of the recomp runtime read. */
#define TEXT_OFF_SYSTEM 0x2126764u
#define SYSTEM_STEP_OFF 0x68u
/* sGameControl pointer global (runtime 0x1a8ca48).  checkAreaMove writes the
   chosen next area/spawn to +0x4a/+0x51 of this object as side effects. */
#define TEXT_OFF_GAMECONTROL 0x188CA48u
#define GC_NEXT_AREA_OFF 0x4Au
#define GC_SPAWN_OFF 0x51u
#define STAGE_FLAGS_OFF 0x1A4u

#define PLAYER_ACT_GROUP 0x2506u /* u16 */
#define PLAYER_ACT_NO 0x250Au    /* u16 */
#define PLAYER_WEAPON_STATE 0x114Cu /* u8: 1 = weapon drawn, 0 = sheathed */
#define PLAYER_HP 0x13D6u        /* s16 */
#define PLAYER_PHYSICS_MODE 0x2505u /* u8: 0 = landed, 2 = airborne */
#define PLAYER_INTERACT_CATEGORY 0x32B4u /* u32: interactable category in range, 0 = none */

/* Switch NpadButton bit for A (interact / confirm). */
#define NPAD_A 0u

/* Climbing chain actually seen in device logs (group 1). */
static const u16 CLIMB_ACTS[] = {
    0x08u, 0x09u, 0x0Au, 0x0Bu, 0x0Cu, 0x1Eu, 0x1Fu, 0x20u, 0x21u, 0x22u,
    0x23u, 0x27u, 0x28u, 0x29u, 0x2Au, 0x2Bu, 0x2Cu, 0x69u, 0x8Cu,
};

#define GROUP_NORMAL 1u
#define GROUP_MOVE 2u
#define GROUP_AIR 4u
#define GROUP_HIT_OR_HOLD 0x40u
#define GROUP_FAINT 0x100u
#define GROUP_CART 0x200u
#define GROUP_ART 0x4000u

/* Group 0x40 knockback / launched-fall action families:
   0x4ba82c {04,05,08,19,24,51,8b} and 0x4bde24 variants 0/1 {21,22}.
   A hunter knocked off the map can remain in one of these indefinitely
   (device logs: 0x40:0x21 and 0x40:0x24). */
static const u16 KNOCK_FALL_ACTS[] = {
    0x04u, 0x05u, 0x08u, 0x19u, 0x21u, 0x22u, 0x24u, 0x51u, 0x8Bu,
};

/* Time is kept in 1/256 of a 60 fps frame (fixed point). */
#define STUCK_FRAMES 60u                  /* 1.0 s inside the trigger */
#define STUCK_UNITS (STUCK_FRAMES * 256u) /* 15360 */

static u32 main_text;
static int (*orig_area_check)(u32 stage);
static u32 logged_allow_mask;
static u32 logged_block;
static u32 logged_no_player;
static u32 logged_hit_block;
static u32 stuck_time; /* 1/256 frame units spent in a suspect state */
static u32 a_prev_down;

static int in_list(u32 value, const u16 *list, u32 count)
{
    for (u32 i = 0; i < count; i++) {
        if (list[i] == value)
            return 1;
    }
    return 0;
}

static u32 local_player(u32 base)
{
    u32 sp = *(volatile u32 *)(uintptr_t)(base + TEXT_OFF_SPLAYER);
    if (sp == 0u)
        return 0u;
    u32 (*fn)(u32) = (u32 (*)(u32))(uintptr_t)(base + TEXT_OFF_LOCAL_PLAYER);
    return fn(sp);
}

static u32 frame_step_units(void)
{
    u32 sys = *(volatile u32 *)(uintptr_t)(main_text + TEXT_OFF_SYSTEM);
    if (sys != 0u) {
        u32 bits = *(volatile u32 *)(uintptr_t)(sys + SYSTEM_STEP_OFF);
        u32 exp = (bits >> 23) & 0xFFu;
        /* Accept positive normal steps around 0.015..8 game frames. */
        if ((bits & 0x80000000u) == 0u && exp >= 121u && exp <= 131u) {
            u32 mant = (bits & 0x7FFFFFu) | 0x800000u;
            u32 shift = 142u - exp;
            u32 inc = mant >> shift;
            if (inc < 4u)
                inc = 4u;
            if (inc > 8192u)
                inc = 8192u;
            return inc;
        }
    }
    return 256u; /* fallback: assume 60 updates per second */
}

/* Probe whether the hunter is inside an area-move trigger that would make
   the original checkAreaMove request a transition.  The original stores
   three values only on a hit (gc+0x4a, gc+0x51, stage+0x1a4 |= 2); restore
   them so the probe has no effect. */
static int probe_trigger(u32 stage)
{
    u32 gc = *(volatile u32 *)(uintptr_t)(main_text + TEXT_OFF_GAMECONTROL);
    u8 old_area = 0u;
    u8 old_spawn = 0u;
    if (gc != 0u) {
        old_area = *(volatile u8 *)(uintptr_t)(gc + GC_NEXT_AREA_OFF);
        old_spawn = *(volatile u8 *)(uintptr_t)(gc + GC_SPAWN_OFF);
    }
    u32 old_flags = *(volatile u32 *)(uintptr_t)(stage + STAGE_FLAGS_OFF);
    u32 ret = (u32)orig_area_check(stage);
    if (gc != 0u) {
        *(volatile u8 *)(uintptr_t)(gc + GC_NEXT_AREA_OFF) = old_area;
        *(volatile u8 *)(uintptr_t)(gc + GC_SPAWN_OFF) = old_spawn;
    }
    *(volatile u32 *)(uintptr_t)(stage + STAGE_FLAGS_OFF) = old_flags;
    return ret != 0u;
}

static int area_check_detour(u32 stage)
{
    u32 player = local_player(main_text);
    u32 group = 0u;
    u32 act = 0u;
    u32 drawn = 1u;
    u32 physics = 0u;
    u32 interact_category = 0u;
    int hp = 0;
    int a_down = 0;
    int a_edge = 0;
    int allow = 0;
    u32 reason = 0u;

    if (player != 0u) {
        group = (u32)*(volatile u16 *)(uintptr_t)(player + PLAYER_ACT_GROUP);
        act = (u32)*(volatile u16 *)(uintptr_t)(player + PLAYER_ACT_NO);
        drawn = (u32)*(volatile u8 *)(uintptr_t)(player + PLAYER_WEAPON_STATE);
        physics = (u32)*(volatile u8 *)(uintptr_t)(player + PLAYER_PHYSICS_MODE);
        interact_category = *(volatile u32 *)(uintptr_t)(player + PLAYER_INTERACT_CATEGORY);
        hp = (int)*(volatile s16 *)(uintptr_t)(player + PLAYER_HP);
        a_down = forge_input_isDown(NPAD_A) ? 1 : 0;
        a_edge = (a_down && !a_prev_down) ? 1 : 0;
        a_prev_down = (u32)a_down;
    }

    if (player == 0u) {
        stuck_time = 0u;
        a_prev_down = 0u;
        if (logged_no_player == 0u) {
            logged_no_player = 1u;
            forge_log(1, "[noarea] block: local player unavailable");
        }
        return 0;
    }

    int hit_group = (group == GROUP_HIT_OR_HOLD);
    int knock_act = hit_group &&
                    in_list(act, KNOCK_FALL_ACTS,
                            sizeof(KNOCK_FALL_ACTS) / sizeof(KNOCK_FALL_ACTS[0]));
    int air_group = (group == GROUP_AIR);
    int climb_act = (group == GROUP_NORMAL) &&
                    in_list(act, CLIMB_ACTS, sizeof(CLIMB_ACTS) / sizeof(CLIMB_ACTS[0]));
    int blocked_group = (hp <= 0 || group == GROUP_FAINT ||
                         group == GROUP_CART || group == GROUP_ART);

    /* Suspect states: a short-lived knockback / airborne state that is only
       reachable because the exit transition is being refused.  Track how
       long it has lasted; anything normal lands or recovers well before
       STUCK_FRAMES and resets the timer. */
    int suspect = 0;
    if (!blocked_group) {
        if (hit_group)
            suspect = knock_act || (physics != 0u);
        else if (!air_group && !climb_act && physics != 0u)
            suspect = 1;
    }
    int stuck_escape = 0;
    if (suspect) {
        if (probe_trigger(stage)) {
            u32 inc = frame_step_units();
            if (stuck_time <= 0xFFFF0000u - inc)
                stuck_time += inc;
            else
                stuck_time = 0xFFFF0000u;
        } else {
            stuck_time = 0u;
        }
        stuck_escape = (stuck_time >= STUCK_UNITS);
    } else {
        stuck_time = 0u;
    }

    /* Never let a normal hit / knocked-down / hold state transition.  A
       knock/fall state only gets through once it has persisted for
       STUCK_FRAMES of game time (stuck_escape).  A does not open group
       0x40 (an A press during a normal knockback must not change area). */
    if (hp <= 0 || group == GROUP_FAINT || group == GROUP_CART ||
        group == GROUP_ART || (hit_group && !stuck_escape) ||
        (suspect && !stuck_escape)) {
        if (group == GROUP_HIT_OR_HOLD && logged_hit_block == 0u) {
            logged_hit_block = 1u;
            forge_log(1, "[noarea] blocked hit/hold: group=%04x act=%04x drawn=%u hp=%d physics=%u cat=%u A=%d",
                      group, act, drawn, hp, physics, interact_category, a_down);
        }
        if (logged_block == 0u) {
            logged_block = 1u;
            forge_log(1, "[noarea] block first: group=%04x act=%04x drawn=%u hp=%d physics=%u cat=%u A=%d",
                      group, act, drawn, hp, physics, interact_category, a_down);
        }
        return 0;
    }

    int ground = (group == GROUP_NORMAL || group == GROUP_MOVE);

    int climb = climb_act;
    int jump = air_group;
    /* Manual A only in normal standing/walking/running poses and when no
       interactable is in range; otherwise A belongs to the game (carve,
       gather, open, talk). */
    int manual_pose = (group == GROUP_MOVE) ||
                      (group == GROUP_NORMAL && (act == 0u || act == 7u));
    int manual = ground && manual_pose && (drawn == 0u) &&
                 (interact_category == 0u) && a_edge;

    if (manual) {
        allow = 1;
        reason = 1u; /* manual sheathed A with no interactable in range */
    } else if (climb) {
        allow = 1;
        reason = 2u; /* climb */
    } else if (jump) {
        allow = 1;
        reason = 3u; /* jump/air */
    } else if (stuck_escape) {
        allow = 1;
        reason = 4u; /* stuck off the map for 5 s: let the original run */
    }

    if (allow) {
        u32 bit = 1u << (reason - 1u);
        u32 ret = (u32)orig_area_check(stage);
        if (ret != 0u && (logged_allow_mask & bit) == 0u) {
            logged_allow_mask |= bit;
            forge_log(1, "[noarea] allow: reason=%u group=%04x act=%04x drawn=%u hp=%d physics=%u cat=%u A=%d stuck=%u",
                      reason, group, act, drawn, hp, physics, interact_category, a_down,
                      stuck_time / 256u);
        }
        return (int)ret;
    }

    if (logged_block == 0u) {
        logged_block = 1u;
        forge_log(1, "[noarea] block first: group=%04x act=%04x drawn=%u hp=%d physics=%u cat=%u A=%d",
                  group, act, drawn, hp, physics, interact_category, a_down);
    }
    return 0;
}

EXPORT void forge_onLoad(PluginInitParam *params)
{
    if (!params)
        return;
    params->major = 2;
    params->minor = 0;
    params->patch = 10; /* loader compatibility: Forge 2.0.0 accepts 2.0.x */
    static const char nm[] = "No Area Move (climb/jump natural + manual A)";
    unsigned i = 0;
    for (; i + 1 < sizeof(params->name) && nm[i]; i++)
        params->name[i] = nm[i];
    params->name[i] = 0;
}

EXPORT void forge_onInit(void)
{
    main_text = forge_mem_getMainTextAddr();
    if (!main_text) {
        forge_log(3, "[noarea] main text address is 0: not installed");
        return;
    }

    u32 target = main_text + TEXT_OFF_AREA_CHECK;
    u32 got = *(volatile u32 *)(uintptr_t)target;
    if (got != EXPECT_AREA_PROLOGUE) {
        forge_log(3, "[noarea] bad prologue at %08x: got %08x want %08x, skipped",
                  target, got, EXPECT_AREA_PROLOGUE);
        return;
    }

    Hook hook = forge_hook_create((void *)(uintptr_t)target,
                                  (void *)area_check_detour,
                                  (void **)&orig_area_check);
    (void)hook;
    if (!orig_area_check) {
        forge_log(3, "[noarea] forge_hook_create failed for %08x", target);
        return;
    }

    forge_log(1, "[noarea] loaded base=%08x target=%08x: climb/group4 natural; manual A (sheathed, no interactable) ; knockback/airborne stuck in exit trigger %u game frames (1 s) allowed",
              main_text, target, STUCK_FRAMES);
}
