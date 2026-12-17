/* The real main() of the Windows readers: UTF-8 arguments and UTF-8 fopen (see utf8.h). */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <shellapi.h>
#include <stdio.h>
#include <stdlib.h>

int artfindr_main(int argc, char **argv);

static wchar_t *widen(const char *s)
{
    int n = MultiByteToWideChar(CP_UTF8, 0, s, -1, NULL, 0);
    wchar_t *w = n > 0 ? (wchar_t *)malloc(sizeof(wchar_t) * (size_t)n) : NULL;
    if (w && MultiByteToWideChar(CP_UTF8, 0, s, -1, w, n) <= 0) { free(w); w = NULL; }
    return w;
}

FILE *artfindr_u8fopen(const char *path, const char *mode)
{
    wchar_t *wp = widen(path), *wm = widen(mode);
    FILE *f = (wp && wm) ? _wfopen(wp, wm) : NULL;
    free(wp);
    free(wm);
    return f;
}

int main(void)
{
    int argc = 0;
    LPWSTR *w = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (!w) return 2;
    char **argv = (char **)calloc((size_t)argc + 1, sizeof(char *));
    for (int i = 0; i < argc; i++) {
        int n = WideCharToMultiByte(CP_UTF8, 0, w[i], -1, NULL, 0, NULL, NULL);
        argv[i] = (char *)malloc((size_t)(n > 0 ? n : 1));
        if (n <= 0 || !WideCharToMultiByte(CP_UTF8, 0, w[i], -1, argv[i], n, NULL, NULL)) argv[i][0] = 0;
    }
    LocalFree(w);
    return artfindr_main(argc, argv);
}
