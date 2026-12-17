/* Force-included (-include utf8.h) when the readers are built for Windows (desktop app).
 *
 * The readers take file paths on the command line and open them with fopen. On Windows both are in the old
 * "ANSI" code page, so a drawing in a folder like "Rysunki\Łódź" could not be opened. Here main() gets its
 * arguments as UTF-8 (utf8.c reads the real, wide command line) and fopen takes UTF-8 paths (_wfopen).
 * Nothing changes on Linux: this file is only used by the Windows build. */
#pragma once
#ifdef _WIN32
#ifdef __cplusplus
#include <cstdio>
extern "C" {
#else
#include <stdio.h>
#endif
FILE *artfindr_u8fopen(const char *path, const char *mode);
int artfindr_main(int argc, char **argv);
#ifdef __cplusplus
}
namespace std { using ::artfindr_u8fopen; }
#endif
#define fopen artfindr_u8fopen
#define main artfindr_main
#endif
