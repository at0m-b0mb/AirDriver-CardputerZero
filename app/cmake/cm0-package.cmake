# Install layout and the Debian package for the Cardputer Zero.
#
#   /usr/bin/airdriver-cz                         the panel
#   /usr/lib/airdriver-cz/                        the bridge (Python) and the AirDriver engine
#   /usr/share/airdriver-cz/fonts/                Inter, JetBrains Mono
#   /usr/share/APPLaunch/applications/*.desktop   the launcher entry
#   /usr/share/APPLaunch/share/images/            the launcher icon
#   /var/lib/airdriver-cz/proofs.json             radio-test results (written at run time)

include(GNUInstallDirs)

set(APP_DISPLAY_NAME "AirDriver" CACHE STRING "Launcher name")
set(APP_DEBIAN_REVISION "1" CACHE STRING "Debian revision")
set(APP_MAINTAINER "at0m-b0mb <99875896+at0m-b0mb@users.noreply.github.com>" CACHE STRING "Maintainer")

set(APP_GENERATED_DIR "${CMAKE_CURRENT_BINARY_DIR}/generated/package")
configure_file("${CMAKE_CURRENT_LIST_DIR}/templates/app.desktop.in"
               "${APP_GENERATED_DIR}/airdriver-cz.desktop" @ONLY)

install(TARGETS airdriver_cz RUNTIME DESTINATION bin)

install(DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}/../bridge/"
    DESTINATION lib/airdriver-cz
    PATTERN "tests" EXCLUDE
    PATTERN "__pycache__" EXCLUDE
    PATTERN ".pytest_cache" EXCLUDE
    PATTERN "*.pyc" EXCLUDE
    PATTERN ".DS_Store" EXCLUDE
)

install(FILES
    "${CMAKE_CURRENT_SOURCE_DIR}/assets/fonts/Inter-Regular.ttf"
    "${CMAKE_CURRENT_SOURCE_DIR}/assets/fonts/Inter-SemiBold.ttf"
    "${CMAKE_CURRENT_SOURCE_DIR}/assets/fonts/JetBrainsMono-Regular.ttf"
    "${CMAKE_CURRENT_SOURCE_DIR}/assets/fonts/SourceSerif4-Semibold.ttf"
    DESTINATION share/airdriver-cz/fonts)
install(FILES "${CMAKE_CURRENT_SOURCE_DIR}/assets/images/airdriver-cz_100.png"
    DESTINATION share/APPLaunch/share/images)
install(FILES "${APP_GENERATED_DIR}/airdriver-cz.desktop"
    DESTINATION share/APPLaunch/applications)

install(FILES "${CMAKE_CURRENT_SOURCE_DIR}/../README.md" "${CMAKE_CURRENT_SOURCE_DIR}/../CHANGELOG.md"
    DESTINATION share/doc/airdriver-cz)
install(FILES "${CMAKE_CURRENT_SOURCE_DIR}/../LICENSE" DESTINATION share/doc/airdriver-cz RENAME copyright)
install(FILES "${CMAKE_CURRENT_SOURCE_DIR}/assets/fonts/Inter-OFL.txt"
              "${CMAKE_CURRENT_SOURCE_DIR}/assets/fonts/JetBrainsMono-OFL.txt"
              "${CMAKE_CURRENT_SOURCE_DIR}/assets/fonts/SourceSerif4-OFL.txt"
    DESTINATION share/doc/airdriver-cz)

set(CPACK_GENERATOR "DEB")
set(CPACK_PACKAGING_INSTALL_PREFIX "/usr")
set(CPACK_OUTPUT_FILE_PREFIX "${CMAKE_CURRENT_SOURCE_DIR}/../dist")
set(CPACK_PACKAGE_NAME "airdriver-cz")
set(CPACK_PACKAGE_VERSION "${PROJECT_VERSION}")
set(CPACK_PACKAGE_CONTACT "${APP_MAINTAINER}")
set(CPACK_PACKAGE_DESCRIPTION_SUMMARY "Wi-Fi adapter drivers and compatibility for the Cardputer Zero")
set(CPACK_PACKAGE_DESCRIPTION
"Plug in a USB Wi-Fi adapter and AirDriver says what it is, whether this
 kernel already has a driver for it, and what installing one involves. It
 loads in-kernel drivers, builds out-of-tree ones only when asked, and proves
 monitor mode and injection with a radio test rather than trusting a list.
 The board's own Wi-Fi is never touched.")
set(CPACK_PACKAGE_FILE_NAME "airdriver-cz_${PROJECT_VERSION}-${APP_DEBIAN_REVISION}_arm64")
set(CPACK_DEBIAN_PACKAGE_NAME "airdriver-cz")
set(CPACK_DEBIAN_PACKAGE_VERSION "${PROJECT_VERSION}")
set(CPACK_DEBIAN_PACKAGE_RELEASE "${APP_DEBIAN_REVISION}")
set(CPACK_DEBIAN_PACKAGE_ARCHITECTURE "arm64")
set(CPACK_DEBIAN_PACKAGE_MAINTAINER "${APP_MAINTAINER}")
set(CPACK_DEBIAN_PACKAGE_SECTION "utils")
set(CPACK_DEBIAN_PACKAGE_PRIORITY "optional")
set(CPACK_DEBIAN_PACKAGE_HOMEPAGE "https://github.com/at0m-b0mb/AirDriver")
# shlibdeps reads the binary for its libraries; python3 is the bridge.
set(CPACK_DEBIAN_PACKAGE_SHLIBDEPS ON)
set(CPACK_DEBIAN_PACKAGE_DEPENDS "python3 (>= 3.9), sudo")
# The radio test needs iw and aircrack-ng; out-of-tree builds need dkms and
# git. The app offers to install them, so none is forced on a 512 MB board.
set(CPACK_DEBIAN_PACKAGE_SUGGESTS "iw, aircrack-ng, dkms, git")
set(CPACK_DEBIAN_PACKAGE_CONTROL_STRICT_PERMISSION TRUE)
set(CPACK_DEBIAN_PACKAGE_CONTROL_EXTRA
    "${CMAKE_CURRENT_SOURCE_DIR}/packaging/postinst"
    "${CMAKE_CURRENT_SOURCE_DIR}/packaging/prerm"
    "${CMAKE_CURRENT_SOURCE_DIR}/packaging/postrm")

include(CPack)
