// ReplayDrill native part. Runs inside the game as a UE4SS C++ mod and does
// the raw memory work the Lua side cannot:
//
//   * streams both players' battle fields (move, hit level, throw, outcome,
//     stun, input...) to ReplayDrill_frames.txt while a replay or practice
//     session is running, one line per game frame
//   * writes drill inputs into the practice mode dummy recording slots
//   * calibration helpers: finds loaded movesets and what points at them,
//     and dumps player structs so field offsets can be found by diffing
//
// Every address comes from Mods\ReplayDrill\ReplayDrill.ini. Reads and writes
// go through Read/WriteProcessMemory on our own process, so a wrong offset
// fails the call instead of crashing the game.
//
// The Lua side talks to this thread with commands appended to
// ReplayDrill_cmd.txt (one per line):
//   mode replay|practice|idle   start/stop streaming frames
//   reload                      re-read ReplayDrill.ini
//   find                        moveset scan -> ReplayDrill_found.txt
//   dump <tag>                  player structs -> ReplayDrill_dump_<tag>_p1.bin / _p2.bin
//   load                        ReplayDrill_drills.txt -> recording slots
// and reads ReplayDrill_status.txt back.
//
// Built freestanding (no C runtime) with clang + lld-link; see build.sh.

#include "ue4ss_abi.hpp"

typedef void* HANDLE;
typedef int BOOL;
typedef unsigned long DWORD;
typedef unsigned long long u64;
typedef long long i64;
typedef unsigned int u32;
typedef int i32;
typedef unsigned short u16;
typedef unsigned char u8;

struct MEMORY_BASIC_INFORMATION
{
    void* BaseAddress;
    void* AllocationBase;
    DWORD AllocationProtect;
    unsigned short PartitionId;
    size_t RegionSize;
    DWORD State;
    DWORD Protect;
    DWORD Type;
};

extern "C"
{
    __declspec(dllimport) void* __stdcall GetModuleHandleW(const wchar_t*);
    __declspec(dllimport) HANDLE __stdcall GetCurrentProcess();
    __declspec(dllimport) BOOL __stdcall ReadProcessMemory(HANDLE, const void*, void*, size_t, size_t*);
    __declspec(dllimport) BOOL __stdcall WriteProcessMemory(HANDLE, void*, const void*, size_t, size_t*);
    __declspec(dllimport) size_t __stdcall VirtualQuery(const void*, MEMORY_BASIC_INFORMATION*, size_t);
    __declspec(dllimport) HANDLE __stdcall CreateThread(void*, size_t, DWORD(__stdcall*)(void*), void*, DWORD, DWORD*);
    __declspec(dllimport) void __stdcall Sleep(DWORD);
    __declspec(dllimport) HANDLE __stdcall CreateFileW(const wchar_t*, DWORD, DWORD, void*, DWORD, DWORD, HANDLE);
    __declspec(dllimport) BOOL __stdcall WriteFile(HANDLE, const void*, DWORD, DWORD*, void*);
    __declspec(dllimport) BOOL __stdcall ReadFile(HANDLE, void*, DWORD, DWORD*, void*);
    __declspec(dllimport) BOOL __stdcall CloseHandle(HANDLE);
    __declspec(dllimport) BOOL __stdcall MoveFileExW(const wchar_t*, const wchar_t*, DWORD);
    __declspec(dllimport) BOOL __stdcall DeleteFileW(const wchar_t*);
    __declspec(dllimport) HANDLE __stdcall GetProcessHeap();
    __declspec(dllimport) void* __stdcall HeapAlloc(HANDLE, DWORD, size_t);
    __declspec(dllimport) BOOL __stdcall HeapFree(HANDLE, DWORD, void*);
    __declspec(dllimport) u64 __stdcall GetTickCount64();
    __declspec(dllimport) u32 __stdcall timeBeginPeriod(u32);
}

static const DWORD GENERIC_READ = 0x80000000, GENERIC_WRITE = 0x40000000, FILE_APPEND_DATA = 4;
static const DWORD CREATE_ALWAYS = 2, OPEN_EXISTING = 3, OPEN_ALWAYS = 4;
static const DWORD FILE_SHARE_READ = 1, FILE_SHARE_WRITE = 2, FILE_SHARE_DELETE = 4;
static const DWORD MOVEFILE_REPLACE_EXISTING = 1;
static const HANDLE INVALID_HANDLE = (HANDLE)(i64)-1;
static const DWORD MEM_COMMIT = 0x1000, PAGE_READWRITE = 0x04;

// ---- no-CRT support ---------------------------------------------------------
extern "C" int _fltused = 0;
extern "C" void* memset(void* d, int c, size_t n)
{
    unsigned char* p = (unsigned char*)d;
    while (n--) *p++ = (unsigned char)c;
    return d;
}
extern "C" void* memcpy(void* d, const void* s, size_t n)
{
    unsigned char* p = (unsigned char*)d;
    const unsigned char* q = (const unsigned char*)s;
    while (n--) *p++ = *q++;
    return d;
}
static void* alloc(size_t n) { return HeapAlloc(GetProcessHeap(), 8 /*HEAP_ZERO_MEMORY*/, n); }
static void release(void* p) { if (p) HeapFree(GetProcessHeap(), 0, p); }
void* operator new(size_t n) { return alloc(n); }
void operator delete(void* p) noexcept { release(p); }
void operator delete(void* p, size_t) noexcept { release(p); }
extern "C" BOOL __stdcall _DllMainCRTStartup(void*, DWORD, void*) { return 1; }

static int slen(const char* s) { int n = 0; while (s[n]) ++n; return n; }
static bool sprefix(const char* s, const char* p) { while (*p) if (*s++ != *p++) return false; return true; }
static bool seq(const char* a, const char* b) { while (*a && *a == *b) { ++a; ++b; } return *a == *b; }

// ---- memory -----------------------------------------------------------------
static HANDLE g_self;
static u64 g_image;

static bool rd(u64 addr, void* out, size_t n)
{
    size_t got = 0;
    return addr >= 0x10000 && ReadProcessMemory(g_self, (const void*)addr, out, n, &got) && got == n;
}
static bool wr(u64 addr, const void* in, size_t n)
{
    size_t put = 0;
    return addr >= 0x10000 && WriteProcessMemory(g_self, (void*)addr, in, n, &put) && put == n;
}

// ---- text output --------------------------------------------------------------
struct Buf
{
    char* b;
    int n = 0, cap;
    explicit Buf(int c) : cap(c) { b = (char*)alloc(c); }
    ~Buf() { release(b); }
    void c(char ch) { if (n < cap) b[n++] = ch; }
    void s(const char* t) { while (*t) c(*t++); }
    void u(u64 v)
    {
        char t[24];
        int k = 0;
        do { t[k++] = (char)('0' + v % 10); v /= 10; } while (v);
        while (k) c(t[--k]);
    }
    void i(i64 v) { if (v < 0) { c('-'); u((u64)-v); } else u((u64)v); }
    void x(u64 v)
    {
        s("0x");
        char t[17];
        int k = 0;
        do { int d = (int)(v & 15); t[k++] = (char)(d < 10 ? '0' + d : 'a' + d - 10); v >>= 4; } while (v);
        while (k) c(t[--k]);
    }
};

static void widen(const char* s, wchar_t* out, int max)
{
    int i = 0;
    for (; s[i] && i < max - 1; ++i) out[i] = (wchar_t)(u8)s[i];
    out[i] = 0;
}

static void write_whole(const wchar_t* name, const void* data, int n)
{
    wchar_t tmp[260];
    int i = 0;
    for (; name[i] && i < 250; ++i) tmp[i] = name[i];
    tmp[i++] = L'.'; tmp[i++] = L't'; tmp[i++] = L'm'; tmp[i++] = L'p'; tmp[i] = 0;
    HANDLE f = CreateFileW(tmp, GENERIC_WRITE, FILE_SHARE_READ, 0, CREATE_ALWAYS, 0x80, 0);
    if (f == INVALID_HANDLE) return;
    DWORD w;
    WriteFile(f, data, (DWORD)n, &w, 0);
    CloseHandle(f);
    MoveFileExW(tmp, name, MOVEFILE_REPLACE_EXISTING);
}

static void append(const wchar_t* name, const void* data, int n)
{
    HANDLE f = CreateFileW(name, FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, 0,
                           OPEN_ALWAYS, 0x80, 0);
    if (f == INVALID_HANDLE) return;
    DWORD w;
    WriteFile(f, data, (DWORD)n, &w, 0);
    CloseHandle(f);
}

// Reads a whole file into a zero-terminated heap buffer.
static char* read_whole(const wchar_t* name, int* len)
{
    HANDLE f = CreateFileW(name, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, 0,
                           OPEN_EXISTING, 0x80, 0);
    if (f == INVALID_HANDLE) return 0;
    int cap = 1 << 16, n = 0;
    char* b = (char*)alloc(cap + 1);
    for (;;)
    {
        if (n == cap)
        {
            char* nb = (char*)alloc(cap * 2 + 1);
            memcpy(nb, b, n);
            release(b);
            b = nb;
            cap *= 2;
        }
        DWORD got = 0;
        if (!ReadFile(f, b + n, (DWORD)(cap - n), &got, 0) || got == 0) break;
        n += (int)got;
    }
    CloseHandle(f);
    b[n] = 0;
    if (len) *len = n;
    return b;
}

// ---- number parsing -------------------------------------------------------------
static const char* skip_ws(const char* p) { while (*p == ' ' || *p == '\t') ++p; return p; }

// Decimal or 0x hex, optionally negative (stored two's complement, so adding
// it to an address subtracts).
static bool parse_num(const char*& p, u64& out)
{
    p = skip_ws(p);
    bool neg = *p == '-';
    if (neg) p = skip_ws(p + 1);
    u64 v = 0;
    bool any = false;
    if (p[0] == '0' && (p[1] == 'x' || p[1] == 'X'))
    {
        p += 2;
        for (;; ++p)
        {
            int d = (*p >= '0' && *p <= '9') ? *p - '0' : (*p >= 'a' && *p <= 'f') ? *p - 'a' + 10
                  : (*p >= 'A' && *p <= 'F') ? *p - 'A' + 10 : -1;
            if (d < 0) break;
            v = v * 16 + (u64)d;
            any = true;
        }
    }
    else
        for (; *p >= '0' && *p <= '9'; ++p) { v = v * 10 + (u64)(*p - '0'); any = true; }
    out = neg ? (u64)(-(i64)v) : v;
    return any;
}

static bool parse_hex(const char*& p, u64& out)
{
    u64 v = 0;
    bool any = false;
    for (;; ++p)
    {
        int d = (*p >= '0' && *p <= '9') ? *p - '0' : (*p >= 'a' && *p <= 'f') ? *p - 'a' + 10
              : (*p >= 'A' && *p <= 'F') ? *p - 'A' + 10 : -1;
        if (d < 0) break;
        v = v * 16 + (u64)d;
        any = true;
    }
    out = v;
    return any;
}

// ---- INI ----------------------------------------------------------------------
// Finds "key = value" inside [section]; returns a pointer to the value text
// (ending at newline or ';') or 0.
static const char* ini_get(const char* text, const char* section, const char* key)
{
    if (!text) return 0;
    bool in = false;
    const char* p = text;
    int klen = slen(key);
    while (*p)
    {
        const char* line = skip_ws(p);
        const char* eol = line;
        while (*eol && *eol != '\n') ++eol;
        if (*line == '[')
        {
            const char* q = line + 1;
            int k = 0;
            while (section[k] && q[k] == section[k]) ++k;
            in = section[k] == 0 && q[k] == ']';
        }
        else if (in && sprefix(line, key))
        {
            const char* q = skip_ws(line + klen);
            if (*q == '=') return skip_ws(q + 1);
        }
        p = *eol ? eol + 1 : eol;
    }
    return 0;
}

static u64 ini_num(const char* text, const char* section, const char* key, u64 def)
{
    const char* v = ini_get(text, section, key);
    u64 n;
    return (v && parse_num(v, n)) ? n : def;
}

// "rva, off1, off2..." -> image + rva, then for each offset: read pointer, add offset.
struct Chain { u64 v[10]; int n = 0; };

static Chain ini_chain(const char* text, const char* section, const char* key)
{
    Chain c;
    const char* p = ini_get(text, section, key);
    if (!p) return c;
    while (c.n < 10)
    {
        u64 v;
        if (!parse_num(p, v)) break;
        c.v[c.n++] = v;
        p = skip_ws(p);
        if (*p != ',') break;
        ++p;
    }
    return c;
}

static u64 resolve(const Chain& c)
{
    if (c.n == 0 || c.v[0] == 0) return 0;
    u64 a = g_image + c.v[0];
    for (int i = 1; i < c.n; ++i)
    {
        u64 p;
        if (!rd(a, &p, 8) || p < 0x10000) return 0;
        a = p + c.v[i];
    }
    return a;
}

// ---- config -------------------------------------------------------------------
static const char* FIELD_NAMES[] = {"frame", "char_id", "move_id", "hit_level", "is_throw",
                                    "throw_break", "outcome", "stun", "input", "homing"};
static const int NFIELDS = sizeof(FIELD_NAMES) / sizeof(FIELD_NAMES[0]);

struct Field { u64 off; int size; bool sign; bool set; };

struct Config
{
    char* text = 0;
    Chain p1, p2;
    u64 p2_offset = 0;     // alternative to p2_chain: player 2 = player 1 + this
    u64 struct_size = 0x4000;
    Field f[NFIELDS];
    Chain slots;
    u64 slot_stride = 0, slot_count = 0, length_offset = 0, frames_offset = 0, frame_size = 0, max_frames = 0;
    Chain playback;
    u64 playback_value = 0, playback_size = 4;
};
static Config g_cfg;
static const wchar_t* INI_FILE = L"Mods\\ReplayDrill\\ReplayDrill.ini";

static void load_config()
{
    release(g_cfg.text);
    g_cfg = Config();
    g_cfg.text = read_whole(INI_FILE, 0);
    const char* t = g_cfg.text;
    g_cfg.p1 = ini_chain(t, "players", "p1_chain");
    g_cfg.p2 = ini_chain(t, "players", "p2_chain");
    g_cfg.p2_offset = ini_num(t, "players", "p2_offset", 0);
    g_cfg.struct_size = ini_num(t, "players", "struct_size", 0x4000);
    if (g_cfg.struct_size > 0x100000) g_cfg.struct_size = 0x100000;
    for (int i = 0; i < NFIELDS; ++i)
    {
        Field& fd = g_cfg.f[i];
        fd = {0, 4, false, false};
        const char* p = ini_get(t, "fields", FIELD_NAMES[i]);
        u64 off;
        if (!p || !parse_num(p, off) || off == 0) continue;
        fd.off = off;
        fd.set = true;
        p = skip_ws(p);
        if (*p == ',')
        {
            p = skip_ws(p + 1);
            if (sprefix(p, "u8")) fd.size = 1;
            else if (sprefix(p, "i8")) { fd.size = 1; fd.sign = true; }
            else if (sprefix(p, "u16")) fd.size = 2;
            else if (sprefix(p, "i16")) { fd.size = 2; fd.sign = true; }
            else if (sprefix(p, "i32")) fd.sign = true;
        }
    }
    g_cfg.slots = ini_chain(t, "recording", "slots_chain");
    g_cfg.slot_stride = ini_num(t, "recording", "slot_stride", 0);
    g_cfg.slot_count = ini_num(t, "recording", "slot_count", 0);
    g_cfg.length_offset = ini_num(t, "recording", "length_offset", 0);
    g_cfg.frames_offset = ini_num(t, "recording", "frames_offset", 0);
    g_cfg.frame_size = ini_num(t, "recording", "frame_size", 0);
    g_cfg.max_frames = ini_num(t, "recording", "max_frames", 0);
    g_cfg.playback = ini_chain(t, "recording", "playback_chain");
    g_cfg.playback_value = ini_num(t, "recording", "playback_value", 0);
    g_cfg.playback_size = ini_num(t, "recording", "playback_size", 4);
}

static bool players(u64& a, u64& b)
{
    a = resolve(g_cfg.p1);
    if (!a) return false;
    b = g_cfg.p2.n ? resolve(g_cfg.p2) : (g_cfg.p2_offset ? a + g_cfg.p2_offset : 0);
    return b != 0;
}

static int fields_set()
{
    int n = 0;
    for (int i = 0; i < NFIELDS; ++i) n += g_cfg.f[i].set;
    return n;
}

// ---- status -------------------------------------------------------------------
static const wchar_t* STATUS_FILE = L"ReplayDrill_status.txt";
static const wchar_t* FRAMES_FILE = L"ReplayDrill_frames.txt";
static const wchar_t* CMD_FILE = L"ReplayDrill_cmd.txt";
static const wchar_t* CMD_WORK = L"ReplayDrill_cmd.work";
static const wchar_t* DRILLS_FILE = L"ReplayDrill_drills.txt";
static const wchar_t* FOUND_FILE = L"ReplayDrill_found.txt";

static char g_mode[16] = "idle";
static char g_last[200] = "started";
static u64 g_seq = 0;

static void set_last(const char* a, const char* b = "")
{
    int n = 0;
    while (*a && n < 190) g_last[n++] = *a++;
    while (*b && n < 190) g_last[n++] = *b++;
    g_last[n] = 0;
}

static void publish_status()
{
    Buf o(1024);
    u64 a = 0, b = 0;
    bool ok = players(a, b);
    o.s("RDS1\nseq "); o.u(++g_seq);
    o.s("\nmode "); o.s(g_mode);
    o.s("\nplayers "); o.s(g_cfg.p1.n == 0 ? "unset" : ok ? "ok" : "unresolved");
    o.s("\nfields "); o.u((u64)fields_set());
    o.s("\nrecording "); o.s(g_cfg.slots.n == 0 || !g_cfg.frame_size ? "unset" : resolve(g_cfg.slots) ? "ok" : "unresolved");
    o.s("\nlast "); o.s(g_last);
    o.s("\nend\n");
    write_whole(STATUS_FILE, o.b, o.n);
}

// ---- frame streaming --------------------------------------------------------------
static bool read_field(u64 base, const Field& fd, i64& out)
{
    if (!fd.set) return false;
    u8 raw[4] = {0, 0, 0, 0};
    if (!rd(base + fd.off, raw, (size_t)fd.size)) return false;
    u32 v = (u32)raw[0] | ((u32)raw[1] << 8) | ((u32)raw[2] << 16) | ((u32)raw[3] << 24);
    if (fd.sign)
    {
        if (fd.size == 1) out = (i64)(signed char)v;
        else if (fd.size == 2) out = (i64)(short)v;
        else out = (i64)(i32)v;
    }
    else out = (i64)v;
    return true;
}

struct Snap { i64 v[2][NFIELDS]; bool ok[2][NFIELDS]; };

static bool same(const Snap& a, const Snap& b)
{
    for (int p = 0; p < 2; ++p)
        for (int i = 0; i < NFIELDS; ++i)
            if (a.ok[p][i] != b.ok[p][i] || (a.ok[p][i] && a.v[p][i] != b.v[p][i])) return false;
    return true;
}

static void line_of(const Snap& s, Buf& o)
{
    o.c('F');
    for (int p = 0; p < 2; ++p)
    {
        if (p) o.s(" |");
        for (int i = 0; i < NFIELDS; ++i)
        {
            o.c(' ');
            if (s.ok[p][i]) o.i(s.v[p][i]); else o.c('-');
        }
    }
    o.c('\n');
}

// ---- moveset discovery ------------------------------------------------------------
// A loaded TEKKEN 8 moveset starts with is_written, then "TEK" at +0x8; its
// lists are (pointer, u64 count) pairs, moves at +0x230/+0x238 and cancels at
// +0x1D0/+0x1D8 (layout from the tekkenmods.com moveset documentation).
// Each fighter's battle object holds a pointer to its moveset, so whatever
// points at a moveset is a candidate for the player struct.
struct Region { u64 base, end; };

static int heap_regions(Region* out, int max)
{
    int n = 0;
    MEMORY_BASIC_INFORMATION mbi;
    u64 addr = 0x10000;
    while (n < max && VirtualQuery((void*)addr, &mbi, sizeof mbi))
    {
        u64 b = (u64)mbi.BaseAddress, e = b + mbi.RegionSize;
        if (mbi.State == MEM_COMMIT && (mbi.Protect == PAGE_READWRITE || mbi.Protect == 0x08 /*WRITECOPY*/)) out[n++] = {b, e};
        if (e <= addr) break;
        addr = e;
        if (addr >= 0x7FFFFFFFFFFFull) break;
    }
    return n;
}

static bool in_regions(const Region* r, int n, u64 p)
{
    int lo = 0, hi = n - 1;
    while (lo <= hi)
    {
        int mid = (lo + hi) / 2;
        if (p < r[mid].base) hi = mid - 1;
        else if (p >= r[mid].end) lo = mid + 1;
        else return true;
    }
    return false;
}

static bool looks_like_moveset(u64 a, const Region* r, int nr, u64& moves)
{
    u8 h[0x240];
    if (!rd(a, h, sizeof h)) return false;
    if (h[8] != 'T' || h[9] != 'E' || h[10] != 'K') return false;
    u64 mptr, mcount, cptr, ccount;
    memcpy(&mptr, h + 0x230, 8);
    memcpy(&mcount, h + 0x238, 8);
    memcpy(&cptr, h + 0x1D0, 8);
    memcpy(&ccount, h + 0x1D8, 8);
    if (mcount < 100 || mcount > 20000 || ccount < 100 || ccount > 200000) return false;
    if (!in_regions(r, nr, mptr) || !in_regions(r, nr, cptr)) return false;
    moves = mcount;
    return true;
}

static void find_movesets()
{
    set_last("find: scanning");
    publish_status();
    const int MAXR = 65536;
    Region* r = (Region*)alloc(sizeof(Region) * MAXR);
    int nr = heap_regions(r, MAXR);
    const int MAXM = 16;
    u64 found[MAXM], moves[MAXM];
    int nf = 0;
    const u64 STEP = 0x10000;
    u8* buf = (u8*)alloc(STEP);
    for (int i = 0; i < nr && nf < MAXM; ++i)
        for (u64 w = r[i].base; w < r[i].end && nf < MAXM; w += STEP)
        {
            u64 len = r[i].end - w < STEP ? r[i].end - w : STEP;
            if (!rd(w, buf, len)) continue;
            for (u64 o = 0; o + 11 <= len; o += 8)
                if (buf[o + 8] == 'T' && buf[o + 9] == 'E' && buf[o + 10] == 'K')
                {
                    u64 m;
                    if (looks_like_moveset(w + o, r, nr, m))
                    {
                        bool dup = false;
                        for (int k = 0; k < nf; ++k) dup |= found[k] == w + o;
                        if (!dup && nf < MAXM) { found[nf] = w + o; moves[nf++] = m; }
                    }
                }
        }

    // One pass over memory for every 8-byte slot that points at a moveset.
    const int MAXREF = 64;
    u64* refs = (u64*)alloc(sizeof(u64) * MAXM * MAXREF);
    int nref[MAXM] = {0};
    for (int i = 0; i < nr && nf; ++i)
        for (u64 w = r[i].base; w < r[i].end; w += STEP)
        {
            u64 len = r[i].end - w < STEP ? r[i].end - w : STEP;
            if (!rd(w, buf, len)) continue;
            for (u64 q = 0; q + 8 <= len; q += 8)
            {
                u64 v;
                memcpy(&v, buf + q, 8);
                for (int k = 0; k < nf; ++k)
                    if (v == found[k] && nref[k] < MAXREF) refs[k * MAXREF + nref[k]++] = w + q;
            }
        }

    Buf o(1 << 16);
    o.s("ReplayDrill moveset scan. image base "); o.x(g_image); o.s("\n");
    o.s("Each moveset is followed by every 8-byte slot that points at it (a player struct candidate).\n");
    o.s("Slots inside the game image are shown as image+rva: those are chain starts for ReplayDrill.ini.\n\n");
    for (int k = 0; k < nf; ++k)
    {
        o.s("moveset "); o.x(found[k]); o.s(" moves "); o.u(moves[k]); o.s("\n");
        for (int j = 0; j < nref[k]; ++j)
        {
            u64 at = refs[k * MAXREF + j];
            o.s("  ref "); o.x(at);
            if (at >= g_image && at < g_image + 0x20000000) { o.s(" image+"); o.x(at - g_image); }
            o.s("\n");
        }
    }
    release(refs);
    if (!nf) o.s("no movesets found: load into a match, replay or practice first\n");
    write_whole(FOUND_FILE, o.b, o.n);
    release(buf);
    release(r);
    Buf m(64);
    m.s("find: "); m.u((u64)nf); m.s(" movesets"); m.c(0);
    set_last(m.b);
}

// ---- dumps --------------------------------------------------------------------
static void dump(const char* tag)
{
    u64 a, b;
    if (!players(a, b)) { set_last("dump: players unresolved, set [players] in ReplayDrill.ini"); return; }
    u64 base[2] = {a, b};
    u8* buf = (u8*)alloc(g_cfg.struct_size);
    for (int p = 0; p < 2; ++p)
    {
        // Read page by page so one unmapped page does not lose the whole dump.
        for (u64 o = 0; o < g_cfg.struct_size; o += 0x1000)
        {
            u64 n = g_cfg.struct_size - o < 0x1000 ? g_cfg.struct_size - o : 0x1000;
            if (!rd(base[p] + o, buf + o, n)) memset(buf + o, 0, n);
        }
        Buf name(128);
        name.s("ReplayDrill_dump_");
        for (int i = 0; tag[i] && i < 40; ++i)
        {
            char c = tag[i];
            name.c((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '-' ? c : '_');
        }
        name.s(p ? "_p2.bin" : "_p1.bin");
        name.c(0);
        wchar_t w[160];
        widen(name.b, w, 160);
        write_whole(w, buf, (int)g_cfg.struct_size);
    }
    release(buf);
    set_last("dump: wrote ", tag);
}

// ---- recording slots -----------------------------------------------------------
static void load_drills()
{
    const Config& c = g_cfg;
    u64 base = resolve(c.slots);
    if (!base || !c.frame_size || c.frame_size > 8 || !c.slot_count)
    {
        set_last("load: [recording] in ReplayDrill.ini is not set or does not resolve");
        return;
    }
    int len = 0;
    char* text = read_whole(DRILLS_FILE, &len);
    if (!text || !sprefix(text, "RDD1")) { release(text); set_last("load: no drill file"); return; }
    int loaded = 0, failed = 0;
    for (const char* p = text; *p;)
    {
        const char* eol = p;
        while (*eol && *eol != '\n') ++eol;
        if (sprefix(p, "slot "))
        {
            const char* q = p + 5;
            u64 slot, n;
            if (parse_num(q, slot) && parse_num(q, n) && slot >= 1 && slot <= c.slot_count)
            {
                u64 at = base + (slot - 1) * c.slot_stride;
                if (c.max_frames && n > c.max_frames) n = c.max_frames;
                bool ok = true;
                q = skip_ws(q);
                u64 i = 0;
                for (; i < n && q < eol; ++i)
                {
                    u64 v;
                    if (!parse_hex(q, v)) break;
                    ok &= wr(at + c.frames_offset + i * c.frame_size, &v, (size_t)c.frame_size);
                    if (*q == ',') ++q;
                }
                u32 frames = (u32)i;
                ok &= wr(at + c.length_offset, &frames, 4);
                if (ok) ++loaded; else ++failed;
            }
        }
        p = *eol ? eol + 1 : eol;
    }
    release(text);
    if (resolve(c.playback) && loaded)
    {
        u64 v = c.playback_value;
        wr(resolve(c.playback), &v, c.playback_size > 8 ? 8 : (size_t)c.playback_size);
    }
    Buf m(96);
    m.s("load: "); m.u((u64)loaded); m.s(" slots written");
    if (failed) { m.s(", "); m.u((u64)failed); m.s(" failed"); }
    m.c(0);
    set_last(m.b);
}

// ---- command handling --------------------------------------------------------------
static bool g_stream = false;

static void handle(const char* line)
{
    if (sprefix(line, "mode "))
    {
        const char* m = line + 5;
        int i = 0;
        while (m[i] && m[i] != '\r' && m[i] != '\n' && i < 15) { g_mode[i] = m[i]; ++i; }
        g_mode[i] = 0;
        g_stream = !seq(g_mode, "idle");
        if (g_stream) DeleteFileW(FRAMES_FILE);   // a new session starts a new stream
        set_last("mode ", g_mode);
    }
    else if (sprefix(line, "reload")) { load_config(); set_last("config reloaded"); }
    else if (sprefix(line, "find")) find_movesets();
    else if (sprefix(line, "dump"))
    {
        char tag[48];
        const char* t = skip_ws(line + 4);
        int i = 0;
        while (t[i] && t[i] != '\r' && t[i] != '\n' && i < 47) { tag[i] = t[i]; ++i; }
        tag[i] = 0;
        dump(i ? tag : "snap");
    }
    else if (sprefix(line, "load")) load_drills();
}

static void poll_commands()
{
    if (!MoveFileExW(CMD_FILE, CMD_WORK, MOVEFILE_REPLACE_EXISTING)) return;
    char* text = read_whole(CMD_WORK, 0);
    DeleteFileW(CMD_WORK);
    if (!text) return;
    for (char* p = text; *p;)
    {
        char* eol = p;
        while (*eol && *eol != '\n') ++eol;
        char keep = *eol;
        *eol = 0;
        handle(p);
        if (!keep) break;
        p = eol + 1;
    }
    release(text);
    publish_status();
}

static DWORD __stdcall worker(void*)
{
    g_self = GetCurrentProcess();
    g_image = (u64)GetModuleHandleW(0);
    timeBeginPeriod(1);   // 1 ms sleeps, so no game frame is skipped
    load_config();
    DeleteFileW(CMD_FILE);
    publish_status();

    Buf out(1 << 16);
    Snap last;
    memset(&last, 0, sizeof last);
    bool have_last = false;
    u64 next_cmd = 0, next_flush = 0, next_status = 0;
    for (;;)
    {
        u64 now = GetTickCount64();
        if (now >= next_cmd) { poll_commands(); next_cmd = now + 50; }
        if (g_stream)
        {
            u64 a, b;
            if (players(a, b))
            {
                Snap s;
                u64 base[2] = {a, b};
                for (int p = 0; p < 2; ++p)
                    for (int i = 0; i < NFIELDS; ++i) s.ok[p][i] = read_field(base[p], g_cfg.f[i], s.v[p][i]);
                // With a frame counter, one line per game frame; without, one per change.
                bool fresh = g_cfg.f[0].set ? (!have_last || s.v[0][0] != last.v[0][0]) : (!have_last || !same(s, last));
                if (fresh)
                {
                    line_of(s, out);
                    last = s;
                    have_last = true;
                }
            }
            if ((now >= next_flush || out.n > out.cap - 512) && out.n)
            {
                append(FRAMES_FILE, out.b, out.n);
                out.n = 0;
                next_flush = now + 100;
            }
        }
        else
        {
            have_last = false;
            out.n = 0;
        }
        if (now >= next_status) { publish_status(); next_status = now + 1000; }
        Sleep(1);
    }
}

// ---- UE4SS mod object -------------------------------------------------------
class ReplayDrillMod final : public RC::CppUserModBase
{
  public:
    ReplayDrillMod() = default;
    ~ReplayDrillMod() override = default;
    void on_update() override {}
    void on_unreal_init() override {}
    void on_program_start() override { CreateThread(0, 0, worker, 0, 0, 0); }
    void on_lua_start(RC::WStringViewStandIn, RC::LuaMadeSimple::Lua&, RC::LuaMadeSimple::Lua&,
                      RC::LuaMadeSimple::Lua&, RC::LuaVectorStandIn&) override {}
    void on_lua_start(RC::LuaMadeSimple::Lua&, RC::LuaMadeSimple::Lua&, RC::LuaMadeSimple::Lua&,
                      RC::LuaVectorStandIn&) override {}
    void on_lua_stop(RC::WStringViewStandIn, RC::LuaMadeSimple::Lua&, RC::LuaMadeSimple::Lua&,
                     RC::LuaMadeSimple::Lua&, RC::LuaVectorStandIn&) override {}
    void on_lua_stop(RC::LuaMadeSimple::Lua&, RC::LuaMadeSimple::Lua&, RC::LuaMadeSimple::Lua&,
                     RC::LuaVectorStandIn&) override {}
    void on_dll_load(RC::WStringViewStandIn) override {}
    void render_tab() override {}
};

extern "C" __declspec(dllexport) RC::CppUserModBase* start_mod() { return new ReplayDrillMod(); }
extern "C" __declspec(dllexport) void uninstall_mod(RC::CppUserModBase* mod) { delete mod; }
