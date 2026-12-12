#pragma once

#include "lvgl.h"

#include "keymap.h"

#include <cstddef>
#include <cstdint>

namespace platform {

constexpr size_t kNavKeyCount = 5;
constexpr uint32_t kSpecialKeyBase = keymap::kSpecialKeyBase;
constexpr uint32_t kKeyPrintScreen = keymap::kPrintScreen;
constexpr uint32_t kKeyHelp = keymap::kHelp;

using KeyReleaseListener = void (*)(uint32_t key, const char* key_name, void* user_data);
using GlobalKeyListener = bool (*)(uint32_t key,
                                   const char* key_name,
                                   bool long_pressed,
                                   void* user_data);

void init_key_input(lv_display_t* display);
void attach_key_router(lv_indev_t* indev);
void set_nav_shortcut_mode(bool enabled);
void register_nav_button(size_t index, lv_obj_t* button);
void unregister_nav_button(size_t index, lv_obj_t* button);
void set_key_release_listener(KeyReleaseListener listener, void* user_data);
void clear_key_release_listener(KeyReleaseListener listener, void* user_data);
void set_global_key_listener(GlobalKeyListener listener, void* user_data);
// A held key's autorepeat, as the key it was when it went down. The listener
// decides which keys repeat; the board's keyboard only reports that one is held.
using KeyRepeatListener = void (*)(uint32_t key, void* user_data);
void set_key_repeat_listener(KeyRepeatListener listener, void* user_data);
void clear_key_repeat_listener(KeyRepeatListener listener, void* user_data);
void clear_global_key_listener(GlobalKeyListener listener, void* user_data);
const char* describe_key(uint32_t key);

} // namespace platform
