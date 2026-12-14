/* The c-abi boundary's probe (tak/boundary/probe.py): compiled once a run with the boundary's snippet_compile and -g,
 * then read with its layout_dump and link_defined. What it answers is the C compiler's own word, not a rule:
 *
 *   - the alignment of each basic type inside a struct: the byte where `x` starts in `struct { char c; T x; }`
 *     (the debug info gives each struct's field offsets but not the alignment of a basic type; GCC on i386 puts a
 *     double at byte 4 while its size is 8, and a `double _Complex` is 16 bytes aligned to 8 on x86-64);
 *   - the prefix the platform puts before every C name in an object file (`_` on Mach-O, none on ELF): the name
 *     tak_probe_symbol as link_defined prints it.
 *
 * Each struct has a variable, so the compiler writes its type in the debug info. A type a compiler may lack is in
 * an #if: the probe still compiles, and a field of that type stays "alignment not known".
 */

struct tak_align_char { char c; char x; } tak_v_char;
struct tak_align_schar { char c; signed char x; } tak_v_schar;
struct tak_align_uchar { char c; unsigned char x; } tak_v_uchar;
struct tak_align_short { char c; short x; } tak_v_short;
struct tak_align_ushort { char c; unsigned short x; } tak_v_ushort;
struct tak_align_int { char c; int x; } tak_v_int;
struct tak_align_uint { char c; unsigned int x; } tak_v_uint;
struct tak_align_long { char c; long x; } tak_v_long;
struct tak_align_ulong { char c; unsigned long x; } tak_v_ulong;
struct tak_align_llong { char c; long long x; } tak_v_llong;
struct tak_align_ullong { char c; unsigned long long x; } tak_v_ullong;
struct tak_align_bool { char c; _Bool x; } tak_v_bool;
struct tak_align_float { char c; float x; } tak_v_float;
struct tak_align_double { char c; double x; } tak_v_double;
struct tak_align_ldouble { char c; long double x; } tak_v_ldouble;
struct tak_align_cfloat { char c; float _Complex x; } tak_v_cfloat;
struct tak_align_cdouble { char c; double _Complex x; } tak_v_cdouble;
struct tak_align_cldouble { char c; long double _Complex x; } tak_v_cldouble;
struct tak_align_pointer { char c; void *x; } tak_v_pointer;
struct tak_align_fpointer { char c; void (*x)(void); } tak_v_fpointer;
enum tak_probe_enum { TAK_PROBE_A, TAK_PROBE_B };
struct tak_align_enum { char c; enum tak_probe_enum x; } tak_v_enum;
#ifdef __SIZEOF_INT128__
struct tak_align_int128 { char c; __int128 x; } tak_v_int128;
struct tak_align_uint128 { char c; unsigned __int128 x; } tak_v_uint128;
#endif
#ifdef __FLT16_MAX__
struct tak_align_float16 { char c; _Float16 x; } tak_v_float16;
#endif
#ifdef __FLT128_MAX__
struct tak_align_float128 { char c; _Float128 x; } tak_v_float128;
#endif

int tak_probe_symbol = 1;
