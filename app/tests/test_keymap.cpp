// The device keyboard translation: every printable key arrives as itself, with
// Shift applied, and the bare letters are never turned into arrows here.
#include "check.h"
#include "keymap.h"

using namespace platform::keymap;

int main() {
    CHECK_EQ(translate(ev::kQ), uint32_t('q'));
    CHECK_EQ(translate(ev::kQ, true), uint32_t('Q'));
    CHECK_EQ(translate(ev::kP), uint32_t('p'));
    CHECK_EQ(translate(ev::kA), uint32_t('a'));
    CHECK_EQ(translate(ev::kL), uint32_t('l'));
    CHECK_EQ(translate(ev::kZ), uint32_t('z'));
    CHECK_EQ(translate(ev::kM, true), uint32_t('M'));
    // f, z, x, c stay letters: a password may contain them.
    CHECK_EQ(translate(ev::kA + 3), uint32_t('f'));
    CHECK_EQ(translate(ev::kZ + 1), uint32_t('x'));
    CHECK_EQ(translate(ev::kZ + 2), uint32_t('c'));
    CHECK_EQ(translate(ev::k1), uint32_t('1'));
    CHECK_EQ(translate(ev::k0), uint32_t('0'));
    CHECK_EQ(translate(ev::k1, true), uint32_t('!'));
    CHECK_EQ(translate(ev::k1 + 3, true), uint32_t('$'));
    CHECK_EQ(translate(ev::kMinus), uint32_t('-'));
    CHECK_EQ(translate(ev::kMinus, true), uint32_t('_'));
    CHECK_EQ(translate(ev::kSemicolon, true), uint32_t(':'));   // vid:pid
    CHECK_EQ(translate(ev::kDot), uint32_t('.'));
    CHECK_EQ(translate(ev::kSlash), uint32_t('/'));
    CHECK_EQ(translate(ev::kSpace), uint32_t(' '));
    CHECK_EQ(translate(ev::kEnter), kEnter);
    CHECK_EQ(translate(ev::kKpEnter), kEnter);
    CHECK_EQ(translate(ev::kEsc), kEsc);
    CHECK_EQ(translate(ev::kBackspace), kBackspace);
    CHECK_EQ(translate(ev::kTab), kTab);
    CHECK_EQ(translate(ev::kUp), kUp);
    CHECK_EQ(translate(ev::kDown), kDown);
    CHECK_EQ(translate(ev::kLeft), kLeft);
    CHECK_EQ(translate(ev::kRight), kRight);
    CHECK_EQ(translate(ev::kSysrq), kPrintScreen);
    CHECK_EQ(translate(ev::kLeftShift), 0u);
    CHECK(is_shift(ev::kLeftShift) && is_shift(ev::kRightShift) && !is_shift(ev::kA));
    return finish("keymap");
}
