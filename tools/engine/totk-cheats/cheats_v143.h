#pragma once

#include "runtime.h"

#ifdef __cplusplus
extern "C" {
#endif

int totk_cheats_init(Module *main_module);
void totk_cheats_start(void);

int totk_cheats_count(void);
const char *totk_cheats_name(int index);
int totk_cheats_on(int index);
void totk_cheats_set(int index, int on);
void totk_cheats_all_off(void);

#ifdef __cplusplus
}
#endif
