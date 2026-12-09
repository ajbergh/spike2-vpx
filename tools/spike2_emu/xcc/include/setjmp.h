/* setjmp.h - the part of glibc's <setjmp.h> hwshim.c uses, for a cross
 * compiler with no ARM C library (Fedora's arm-linux-gnu-gcc; see
 * ../arm-linux-gnueabihf-gcc).
 *
 * The functions are the card's own: __sigsetjmp and siglongjmp from its
 * libc.so.6. Only the buffer type and the declarations come from here, so the
 * layout must be at least as large as glibc's on 32-bit ARM:
 *
 *   __jmp_buf          int[64], 8-byte aligned          256 bytes
 *   __mask_was_saved   int                                4 bytes
 *   __saved_mask       __sigset_t, 1024 bits            128 bytes
 *
 * Matching it exactly costs nothing and keeps a buffer of this type valid for
 * any glibc ARM function that is handed one.
 */
#ifndef PAD_XCC_SETJMP_H
#define PAD_XCC_SETJMP_H

typedef int __jmp_buf[64] __attribute__((__aligned__(8)));

struct __jmp_buf_tag {
    __jmp_buf __jmpbuf;
    int __mask_was_saved;
    struct { unsigned long __val[1024 / (8 * sizeof(unsigned long))]; } __saved_mask;
};

typedef struct __jmp_buf_tag jmp_buf[1];
typedef struct __jmp_buf_tag sigjmp_buf[1];

/* returns_twice is what makes the compiler keep locals live across the
 * second return; glibc's header says the same. */
extern int __sigsetjmp(struct __jmp_buf_tag __env[1], int __savemask)
    __attribute__((__nothrow__, __returns_twice__));
extern int _setjmp(struct __jmp_buf_tag __env[1])
    __attribute__((__nothrow__, __returns_twice__));
extern void siglongjmp(sigjmp_buf __env, int __val)
    __attribute__((__nothrow__, __noreturn__));
extern void longjmp(struct __jmp_buf_tag __env[1], int __val)
    __attribute__((__nothrow__, __noreturn__));

#define sigsetjmp(env, savemask) __sigsetjmp(env, savemask)
#define setjmp(env) _setjmp(env)

#endif
