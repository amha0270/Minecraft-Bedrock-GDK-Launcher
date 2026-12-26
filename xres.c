#include <CoreGraphics/CoreGraphics.h>
#include <CoreFoundation/CoreFoundation.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static CFArrayRef copy_all_modes(CGDirectDisplayID did)
{
    CFDictionaryRef opts = CFDictionaryCreate(NULL,
        (const void **)&kCGDisplayShowDuplicateLowResolutionModes,
        (const void **)&kCFBooleanTrue, 1,
        &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
    CFArrayRef modes = CGDisplayCopyAllDisplayModes(did, opts);
    CFRelease(opts);
    return modes;
}

static CGDisplayModeRef find_mode(CGDirectDisplayID did, int w, int h, int pw, int ph,
                                  int exact_pixels, double preferred_hz)
{
    CFArrayRef modes = copy_all_modes(did);
    if (!modes) return NULL;

    CGDisplayModeRef best = NULL;
    double best_hz = -1.0;
    int best_exact_hz = 0;

    CFIndex n = CFArrayGetCount(modes);
    for (CFIndex i = 0; i < n; i++) {
        CGDisplayModeRef m = (CGDisplayModeRef)CFArrayGetValueAtIndex(modes, i);
        if ((int)CGDisplayModeGetWidth(m) != w || (int)CGDisplayModeGetHeight(m) != h)
            continue;
        if (exact_pixels &&
            ((int)CGDisplayModeGetPixelWidth(m) != pw || (int)CGDisplayModeGetPixelHeight(m) != ph))
            continue;

        double hz = CGDisplayModeGetRefreshRate(m);
        int is_preferred = (preferred_hz > 0.0 && fabs(hz - preferred_hz) < 0.5);

        /* Always prefer the highest refresh rate; break ties by matching current hz. */
        if (!best || hz > best_hz + 0.1 ||
            (fabs(hz - best_hz) <= 0.1 && is_preferred && !best_exact_hz)) {
            best = m;
            best_hz = hz;
            best_exact_hz = is_preferred;
        }
    }
    if (best) CFRetain(best);
    CFRelease(modes);
    return best;
}

typedef struct {
    size_t w;
    size_t h;
    size_t pw;
    size_t ph;
    double hz;
} ModeEntry;

static int cmp_mode_entry(const void *a, const void *b)
{
    const ModeEntry *ma = (const ModeEntry *)a;
    const ModeEntry *mb = (const ModeEntry *)b;
    if (ma->pw != mb->pw) return (ma->pw < mb->pw) ? -1 : 1;
    if (ma->ph != mb->ph) return (ma->ph < mb->ph) ? -1 : 1;
    if (ma->w != mb->w) return (ma->w < mb->w) ? -1 : 1;
    if (ma->h != mb->h) return (ma->h < mb->h) ? -1 : 1;
    return 0;
}

static int list_modes(CGDirectDisplayID did)
{
    CFArrayRef modes = copy_all_modes(did);
    if (!modes) return 1;

    CFIndex n = CFArrayGetCount(modes);
    ModeEntry *entries = calloc((size_t)(n > 0 ? n : 1), sizeof(ModeEntry));
    if (!entries) {
        CFRelease(modes);
        return 1;
    }

    size_t count = 0;
    for (CFIndex i = 0; i < n; i++) {
        CGDisplayModeRef m = (CGDisplayModeRef)CFArrayGetValueAtIndex(modes, i);
        size_t w = CGDisplayModeGetWidth(m);
        size_t h = CGDisplayModeGetHeight(m);
        size_t pw = CGDisplayModeGetPixelWidth(m);
        size_t ph = CGDisplayModeGetPixelHeight(m);
        double hz = CGDisplayModeGetRefreshRate(m);

        size_t found = count;
        for (size_t j = 0; j < count; j++) {
            if (entries[j].w == w && entries[j].h == h &&
                entries[j].pw == pw && entries[j].ph == ph) {
                found = j;
                break;
            }
        }
        if (found == count) {
            entries[count++] = (ModeEntry){w, h, pw, ph, hz};
        } else if (hz > entries[found].hz) {
            entries[found].hz = hz;
        }
    }

    qsort(entries, count, sizeof(ModeEntry), cmp_mode_entry);
    for (size_t i = 0; i < count; i++) {
        printf("%zu %zu %zu %zu %.2f\n",
               entries[i].w, entries[i].h, entries[i].pw, entries[i].ph, entries[i].hz);
    }

    free(entries);
    CFRelease(modes);
    return 0;
}

int main(int argc, char **argv)
{
    CGDirectDisplayID did = CGMainDisplayID();

    if (argc >= 2 && (strcmp(argv[1], "--list") == 0 || strcmp(argv[1], "-l") == 0)) {
        return list_modes(did);
    }

    CGDisplayModeRef cur = CGDisplayCopyDisplayMode(did);
    if (!cur) return 1;

    if (argc < 3) {
        printf("%zu %zu %zu %zu\n",
               CGDisplayModeGetWidth(cur), CGDisplayModeGetHeight(cur),
               CGDisplayModeGetPixelWidth(cur), CGDisplayModeGetPixelHeight(cur));
        CFRelease(cur);
        return 0;
    }

    int w = atoi(argv[1]), h = atoi(argv[2]);
    int pw = argc > 3 ? atoi(argv[3]) : w;
    int ph = argc > 4 ? atoi(argv[4]) : h;
    double cur_hz = CGDisplayModeGetRefreshRate(cur);

    if ((int)CGDisplayModeGetWidth(cur) == w && (int)CGDisplayModeGetHeight(cur) == h &&
        (int)CGDisplayModeGetPixelWidth(cur) == pw && (int)CGDisplayModeGetPixelHeight(cur) == ph) {
        CFRelease(cur);
        return 0;
    }
    CFRelease(cur);

    CGDisplayModeRef target = find_mode(did, w, h, pw, ph, 1, cur_hz);
    if (!target) target = find_mode(did, w, h, pw, ph, 0, cur_hz);
    if (!target) return 2;

    CGDisplayConfigRef cfg;
    CGError err = CGBeginDisplayConfiguration(&cfg);
    if (err != kCGErrorSuccess) {
        CFRelease(target);
        return 3;
    }
    err = CGConfigureDisplayWithDisplayMode(cfg, did, target, NULL);
    if (err == kCGErrorSuccess)
        err = CGCompleteDisplayConfiguration(cfg, kCGConfigureForSession);
    else
        CGCancelDisplayConfiguration(cfg);

    CFRelease(target);
    return err == kCGErrorSuccess ? 0 : 4;
}
