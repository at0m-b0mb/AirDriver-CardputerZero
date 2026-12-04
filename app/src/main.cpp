#include "app.h"

#include <cstdio>
#include <string>

int main(int argc, char** argv) {
    for (int i = 1; i < argc; ++i) {
        const std::string arg(argv[i]);
        if (arg == "--version") {
            std::printf("airdriver-cz %s\n", AIRDRIVER_CZ_VERSION);
            return 0;
        }
        if (arg == "--help" || arg == "-h") {
            std::printf(
                "airdriver-cz -- Wi-Fi adapter drivers for the Cardputer Zero\n\n"
                "  (no arguments)   run the panel\n"
                "  --version        print the version\n\n"
                "The bridge can also be used from a shell:\n"
                "  python3 -I /usr/lib/airdriver-cz/run.py snapshot\n");
            return 0;
        }
        std::fprintf(stderr, "unknown option: %s (try --help)\n", argv[i]);
        return 2;
    }
    app::Application application;
    return application.run();
}
