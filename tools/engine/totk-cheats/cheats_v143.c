/*
 * Tears of the Kingdom 1.4.3 live cheat switches.
 *
 * The definitions are the player's Atmosphère text file, compiled into the
 * runtime as bytes. Only groups made entirely of 040A0000 / 080A0000 writes
 * with a matching entry in the file's "one-click restore" table are exposed.
 * Pointer chains and key-conditioned groups are left out rather than turning
 * an incomplete program into a switch.
 *
 * Mac code pages stay RX. A second mach_vm_remap of main's physical pages is
 * RW, so a toggle never changes the permissions of the mapping the game runs
 * from. Writes are one aligned instruction word and the instruction cache is
 * invalidated after each one.
 */
#include "cheats_v143.h"
#include "mach_vm_compat.h"
#include "text_padding_v143.h"

#include <TargetConditionals.h>
#include <limits.h>
#include <mach/mach.h>
#include <mach/mach_vm.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/mman.h>
#include <unistd.h>
#include <libkern/OSCacheControl.h>

#include "cheats_v143_data.h"

#define CHEAT_MAX 96
#define CHEAT_WRITES_MAX 16
#define CHEAT_ORIGINALS_MAX 1024

typedef struct {
    uint32_t off;
    uint32_t original;
    uint32_t replacement;
} CheatWrite;

typedef struct {
    char name[128];
    CheatWrite writes[CHEAT_WRITES_MAX];
    int nwrites;
    int on;
    int custom_pickup;
} Cheat;

static Cheat g_cheats[CHEAT_MAX];
static int g_ncheats;
static Module *g_main;
static uint8_t *g_alias;
static int g_before_seal;

static uint32_t g_original_off[CHEAT_ORIGINALS_MAX];
static uint32_t g_original_word[CHEAT_ORIGINALS_MAX];
static int g_noriginals;

static int add_original(uint32_t off, uint32_t word) {
    for (int i = 0; i < g_noriginals; i++)
        if (g_original_off[i] == off) return 1;
    if (g_noriginals >= CHEAT_ORIGINALS_MAX) return 0;
    g_original_off[g_noriginals] = off;
    g_original_word[g_noriginals++] = word;
    return 1;
}

static int find_original(uint32_t off, uint32_t *word) {
    for (int i = 0; i < g_noriginals; i++)
        if (g_original_off[i] == off) {
            *word = g_original_word[i];
            return 1;
        }
    return 0;
}

static int looks_like_code(const char *s) {
    int n = 0;
    while (s[n]) {
        char c = s[n];
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F'))) break;
        n++;
    }
    return n >= 8;
}

static int parse_number(const char *s, unsigned long long *v) {
    if (!s || !*s) return 0;
    char *end = NULL;
    *v = strtoull(s, &end, 16);
    return end && *end == 0;
}

static int add_write(Cheat *c, uint32_t off, uint32_t replacement) {
    uint32_t original = 0;
    if (!find_original(off, &original)) {
        fprintf(stderr, "[totk-cheats] %s: no original word at main+%#x; group disabled\n", c->name, off);
        return 0;
    }
    for (int i = 0; i < c->nwrites; i++) {
        if (c->writes[i].off == off) {
            c->writes[i].replacement = replacement;
            return 1;
        }
    }
    if (c->nwrites >= CHEAT_WRITES_MAX) {
        fprintf(stderr, "[totk-cheats] %s: more than %d writes; group disabled\n", c->name, CHEAT_WRITES_MAX);
        return -1;
    }
    c->writes[c->nwrites++] = (CheatWrite){off, original, replacement};
    return 1;
}

static int add_code_line(Cheat *c, char *line) {
    char *save = NULL;
    char *op = strtok_r(line, " \t\r\n", &save);
    char *off_s = strtok_r(NULL, " \t\r\n", &save);
    unsigned long long off = 0;
    if (!op || !off_s || !parse_number(off_s, &off) || off > UINT32_MAX) return 0;

    if (!strcmp(op, "040A0000")) {
        char *word_s = strtok_r(NULL, " \t\r\n", &save);
        unsigned long long word = 0;
        if (!parse_number(word_s, &word) || word > UINT32_MAX) return -1;
        return add_write(c, (uint32_t)off, (uint32_t)word);
    }
    if (!strcmp(op, "080A0000")) {
        char *a_s = strtok_r(NULL, " \t\r\n", &save);
        char *b_s = strtok_r(NULL, " \t\r\n", &save);
        unsigned long long a = 0, b = 0;
        if (!parse_number(a_s, &a) || !parse_number(b_s, &b) || a > UINT32_MAX || b > UINT32_MAX) return -1;
        int ok = add_write(c, (uint32_t)off, (uint32_t)a);
        if (ok <= 0) return ok;
        return add_write(c, (uint32_t)off + 4, (uint32_t)b);
    }
    return -1;
}

static int nwrites_total(const Cheat *c) {
    int n = c->nwrites;
    return c->custom_pickup ? n + 1 : n;
}

static int same_site(const Cheat *a, const Cheat *b) {
    if (a->custom_pickup && b->custom_pickup) return 1;
    for (int i = 0; i < a->nwrites; i++) {
        for (int j = 0; j < b->nwrites; j++)
            if (a->writes[i].off == b->writes[j].off) return 1;
        if (b->custom_pickup && a->writes[i].off == 0x00a77b40u) return 1;
    }
    if (a->custom_pickup) {
        for (int j = 0; j < b->nwrites; j++)
            if (b->writes[j].off == 0x00a77b40u) return 1;
    }
    return 0;
}

static void append_cheat(const Cheat *c) {
    if (!c->name[0] || !nwrites_total(c)) return;
    if (g_ncheats >= CHEAT_MAX) return;
    g_cheats[g_ncheats++] = *c;
}

static uint32_t branch_word(uint64_t from, uint64_t to) {
    int64_t d = ((int64_t)to - (int64_t)from) >> 2;
    if (d < -(1 << 25) || d >= (1 << 25)) return 0;
    return 0x14000000u | ((uint32_t)d & 0x03ffffffu);
}

static uint8_t *code_alias(void) {
#if TARGET_OS_IPHONE
    return NULL;
#else
    if (g_alias || !g_main || !g_main->base || !g_main->size) return g_alias;
    long pg = sysconf(_SC_PAGESIZE);
    if (pg <= 0) pg = 0x4000;
    uint64_t size = ((uint64_t)g_main->size + (uint64_t)pg - 1) & ~((uint64_t)pg - 1);
    mach_vm_address_t dst = 0;
    vm_prot_t cur = 0, max = 0;
    kern_return_t kr = mach_vm_remap(mach_task_self(), &dst, size, 0, VM_FLAGS_ANYWHERE,
                                     mach_task_self(), (mach_vm_address_t)(uintptr_t)g_main->base, FALSE,
                                     &cur, &max, VM_INHERIT_SHARE);
    if (kr != KERN_SUCCESS) {
        fprintf(stderr, "[totk-cheats] writable code alias failed: %d\n", kr);
        return NULL;
    }
    kr = mach_vm_protect(mach_task_self(), dst, size, FALSE, VM_PROT_READ | VM_PROT_WRITE);
    if (kr != KERN_SUCCESS) {
        fprintf(stderr, "[totk-cheats] writable code alias protect failed: %d\n", kr);
        mach_vm_deallocate(mach_task_self(), dst, size);
        return NULL;
    }
    g_alias = (uint8_t *)(uintptr_t)dst;
    return g_alias;
#endif
}

static int write_word(uint32_t off, uint32_t word) {
    if (!g_main || off > g_main->text_end || g_main->text_end - off < 4) return 0;
    uint8_t *base = g_before_seal ? g_main->base : code_alias();
    if (!base) return 0;
    memcpy(base + off, &word, sizeof word);
    sys_icache_invalidate(g_main->base + off, sizeof word);
    return 1;
}

static int write_original(CheatWrite *w) {
    return write_word(w->off, w->original);
}

static int write_replacement(CheatWrite *w) {
    return write_word(w->off, w->replacement);
}

static int pickup_supported(void) {
    uint32_t original = 0;
    uint64_t stub = ((g_main->text_end + 15) & ~15ULL) + PAD_V143_CHEAT;
    return find_original(0x00a77b40u, &original) && original == 0x0b0300c3u &&
           stub + PAD_V143_CHEAT_LEN <= ((g_main->text_end + 0x3fff) & ~0x3fffULL) &&
           branch_word(0x00a77b40u, stub) && branch_word(stub + 8, 0x00a77b44u);
}

static void pickup_install_stub(void) {
    uint64_t base = (g_main->text_end + 15) & ~15ULL;
    uint64_t stub = base + PAD_V143_CHEAT;
    uint32_t words[3] = {
        0x52800c87u,                 /* mov w7, #100 */
        0x1b071863u,                 /* madd w3, w3, w7, w6 */
        branch_word(stub + 8, 0x00a77b44u)
    };
    if (g_before_seal) {
        memcpy(g_main->base + stub, words, sizeof words);
    } else {
        uint8_t *alias = code_alias();
        if (!alias) return;
        memcpy(alias + stub, words, sizeof words);
        sys_icache_invalidate(g_main->base + stub, sizeof words);
    }
}

static int pickup_apply(int on) {
    if (!pickup_supported()) return 0;
    pickup_install_stub();
    return write_word(0x00a77b40u, on ? branch_word(0x00a77b40u, ((g_main->text_end + 15) & ~15ULL) + PAD_V143_CHEAT)
                                      : 0x0b0300c3u);
}

static int apply_one(int index, int on, int save);

static int apply_site(Cheat *c, int on, int save) {
    (void)save;
    if (c->custom_pickup) return pickup_apply(on);
    for (int i = 0; i < c->nwrites; i++) {
        int ok = on ? write_replacement(&c->writes[i]) : write_original(&c->writes[i]);
        if (!ok) return 0;
    }
    return 1;
}

static int state_path(char *path, size_t size) {
    const char *controls = getenv("TOTK_CONTROLS");
    if (!controls || !*controls) return 0;
    const char *slash = strrchr(controls, '/');
    int n = slash ? snprintf(path, size, "%.*s/totk-cheats-v143.txt", (int)(slash - controls), controls)
                  : snprintf(path, size, "totk-cheats-v143.txt");
    return n > 0 && (size_t)n < size;
}

static const char *state_key(int index) {
    Cheat *c = &g_cheats[index];
    if (c->custom_pickup) return "items=2";
    if (!strcmp(c->name, "跳得更高")) return "jump=1";
    if (!strcmp(c->name, "物品 x999")) return "items=1";
    return c->name;
}

static void state_save(void) {
    char path[PATH_MAX], tmp[PATH_MAX];
    if (!state_path(path, sizeof path)) return;
    snprintf(tmp, sizeof tmp, "%s.tmp", path);
    FILE *f = fopen(tmp, "w");
    if (!f) return;
    for (int i = 0; i < g_ncheats; i++) {
        if (!g_cheats[i].on) continue;
        if (g_cheats[i].custom_pickup) fputs("items=2\n", f);
        else if (!strcmp(g_cheats[i].name, "跳得更高")) fputs("jump=1\n", f);
        else if (!strcmp(g_cheats[i].name, "物品 x999")) fputs("items=1\n", f);
        else fprintf(f, "%s=1\n", g_cheats[i].name);
    }
    int bad = ferror(f);
    if (fclose(f) || bad || rename(tmp, path)) unlink(tmp);
}

static int state_matches(const char *line, int index) {
    char want[256];
    snprintf(want, sizeof want, "%s", state_key(index));
    size_t n = strlen(want);
    if (!strncmp(line, want, n) && (line[n] == '=' || line[n] == '\n' || line[n] == '\r' || line[n] == 0)) return 1;
    return 0;
}

static void state_load(void) {
    char path[PATH_MAX], line[384];
    if (!state_path(path, sizeof path)) return;
    FILE *f = fopen(path, "r");
    if (!f) return;
    while (fgets(line, sizeof line, f)) {
        for (int i = 0; i < g_ncheats; i++)
            if (state_matches(line, i)) g_cheats[i].on = 1;
    }
    fclose(f);
}

static int apply_one(int index, int on, int save) {
    if (index < 0 || index >= g_ncheats) return 0;
    Cheat *c = &g_cheats[index];
    if (on) {
        for (int i = 0; i < g_ncheats; i++) {
            if (i == index || !g_cheats[i].on || !same_site(c, &g_cheats[i])) continue;
            g_cheats[i].on = 0;
            if (!apply_site(&g_cheats[i], 0, 0))
                fprintf(stderr, "[totk-cheats] could not turn off conflicting %s\n", g_cheats[i].name);
        }
    }
    if (!apply_site(c, on, save)) {
        fprintf(stderr, "[totk-cheats] %s: code write failed\n", c->name);
        return 0;
    }
    c->on = !!on;
    return 1;
}

int totk_cheats_init(Module *main_module) {
    g_main = main_module;
    g_before_seal = 1;
    g_ncheats = 0;
    g_noriginals = 0;
    char text[sizeof totk_cheats_v143_source + 1];
    size_t len = totk_cheats_v143_source_len < sizeof text - 1 ? totk_cheats_v143_source_len : sizeof text - 1;
    memcpy(text, totk_cheats_v143_source, len);
    text[len] = 0;

    int in_restore = 0;
    Cheat pending = {0};
    int pending_bad = 0;
    char *line_save = NULL;
    for (char *line = strtok_r(text, "\n", &line_save); line; line = strtok_r(NULL, "\n", &line_save)) {
        while (*line == ' ' || *line == '\t' || *line == '\r') line++;
        if (*line == '[') {
            if (pending.nwrites && !pending_bad) append_cheat(&pending);
            memset(&pending, 0, sizeof pending);
            pending_bad = 0;
            char *end = strchr(line + 1, ']');
            if (!end) continue;
            size_t n = (size_t)(end - line - 1);
            if (n >= sizeof pending.name) n = sizeof pending.name - 1;
            memcpy(pending.name, line + 1, n);
            pending.name[n] = 0;
            in_restore = !strcmp(pending.name, "一键还原");
            continue;
        }
        if (!looks_like_code(line)) continue;
        if (in_restore) {
            char *save = NULL;
            char *op = strtok_r(line, " \t\r", &save);
            char *off_s = strtok_r(NULL, " \t\r", &save);
            unsigned long long off = 0;
            if (!op || !off_s || !parse_number(off_s, &off) || off > UINT32_MAX) continue;
            if (!strcmp(op, "040A0000")) {
                char *w_s = strtok_r(NULL, " \t\r", &save);
                unsigned long long w = 0;
                if (parse_number(w_s, &w) && w <= UINT32_MAX) add_original((uint32_t)off, (uint32_t)w);
            } else if (!strcmp(op, "080A0000")) {
                char *a_s = strtok_r(NULL, " \t\r", &save);
                char *b_s = strtok_r(NULL, " \t\r", &save);
                unsigned long long a = 0, b = 0;
                if (parse_number(a_s, &a) && parse_number(b_s, &b) && a <= UINT32_MAX && b <= UINT32_MAX) {
                    add_original((uint32_t)off, (uint32_t)a);
                    add_original((uint32_t)off + 4, (uint32_t)b);
                }
            }
            continue;
        }
        char copy[1024];
        snprintf(copy, sizeof copy, "%s", line);
        int r = add_code_line(&pending, copy);
        if (r <= 0) pending_bad = 1;
    }
    if (pending.nwrites && !pending_bad) append_cheat(&pending);

    if (pickup_supported()) {
        Cheat pickup = {0};
        snprintf(pickup.name, sizeof pickup.name, "拾取 ×100（放地上再拾取）");
        pickup.custom_pickup = 1;
        append_cheat(&pickup);
    }

    for (int i = 0; i < g_ncheats; i++) {
        for (int k = 0; k < g_cheats[i].nwrites; k++) {
            uint32_t word = 0;
            if (g_cheats[i].writes[k].off + 4 > g_main->text_end) {
                g_cheats[i].on = 0;
                g_cheats[i].nwrites = 0;
                break;
            }
            memcpy(&word, g_main->base + g_cheats[i].writes[k].off, 4);
            if (word != g_cheats[i].writes[k].original) {
                fprintf(stderr, "[totk-cheats] %s: main+%#x is %08x, expected %08x; disabled\n",
                        g_cheats[i].name, g_cheats[i].writes[k].off, word, g_cheats[i].writes[k].original);
                g_cheats[i].on = 0;
                g_cheats[i].nwrites = 0;
                break;
            }
        }
    }
    for (int i = 0; i < g_ncheats;) {
        if (!g_cheats[i].nwrites && !g_cheats[i].custom_pickup) {
            for (int j = i; j + 1 < g_ncheats; j++) g_cheats[j] = g_cheats[j + 1];
            g_ncheats--;
        } else i++;
    }
    state_load();
    fprintf(stderr, "[totk-cheats] %d switchable 1.4.3 groups\n", g_ncheats);
    return g_ncheats;
}

void totk_cheats_start(void) {
    for (int i = 0; i < g_ncheats; i++) {
        int want = g_cheats[i].on;
        g_cheats[i].on = 0;
        if (want) apply_one(i, 1, 0);
    }
    g_before_seal = 0;
    state_save();
}

int totk_cheats_count(void) { return g_ncheats; }

const char *totk_cheats_name(int index) {
    return index >= 0 && index < g_ncheats ? g_cheats[index].name : "";
}

int totk_cheats_on(int index) {
    return index >= 0 && index < g_ncheats && g_cheats[index].on;
}

void totk_cheats_set(int index, int on) {
    if (apply_one(index, !!on, 1)) state_save();
}

void totk_cheats_all_off(void) {
    for (int i = 0; i < g_ncheats; i++)
        if (g_cheats[i].on) apply_one(i, 0, 0);
    state_save();
}
