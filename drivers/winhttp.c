/* c_winhttp -- HTTP(S) for Tulip 2 on Windows.
 *
 * MicroPython's windows port has no socket module, so net.py's socket
 * backend cannot run there. This is its Windows backend, the same shape
 * as its browser one (fetch): start a request, return at once, and let
 * net.poll() ask each frame whether it has landed.
 *
 * ONE THREAD PER REQUEST, doing plain synchronous WinHTTP. The thread
 * never touches the MicroPython VM -- it is not reentrant -- and never
 * allocates from the GC heap: everything it fills is malloc'd, and poll()
 * copies the body into a bytes object on the VM's own thread and frees
 * the rest. A request cancelled mid-flight is ORPHANED: the thread runs to
 * the end of whatever call it is in, sees the flag, and frees its own slot.
 *
 * WinHTTP VERIFIES CERTIFICATES against the Windows store, which the
 * socket backend does not do anywhere -- so on this one target https is
 * authenticated as well as encrypted. It also honours the system proxy.
 *
 *   c_winhttp.start(method, url, headers, body, timeout_ms) -> id
 *   c_winhttp.poll(id)     -> None while running, else
 *                             (status, content_type, content_length, body, error)
 *   c_winhttp.progress(id) -> (got, total or -1)
 *   c_winhttp.cancel(id)
 */
#include <windows.h>
#include <winhttp.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>

#include "py/runtime.h"
#include "py/objstr.h"
#include "py/mperrno.h"

#define MAX_REQ 16

enum { FREE = 0, RUNNING, DONE, ORPHANED };

typedef struct {
    volatile LONG state;
    volatile LONG cancel;
    HANDLE thread;
    wchar_t *method, *url, *headers;
    char *body;
    DWORD body_len;
    DWORD timeout_ms;
    /* results, written by the thread, read after state == DONE */
    int status;
    char *data;
    size_t len, cap;
    volatile LONG64 got, total;
    char ctype[128];
    char err[256];
} req_t;

static req_t reqs[MAX_REQ];

static wchar_t *widen(const char *s)
{
    int n = MultiByteToWideChar(CP_UTF8, 0, s, -1, NULL, 0);
    wchar_t *w = malloc(sizeof(wchar_t) * (n > 0 ? n : 1));
    if (!w) return NULL;
    if (n <= 0) { w[0] = 0; return w; }
    MultiByteToWideChar(CP_UTF8, 0, s, -1, w, n);
    return w;
}

static void release(req_t *r)
{
    free(r->method); free(r->url); free(r->headers);
    free(r->body); free(r->data);
    if (r->thread) CloseHandle(r->thread);
    memset(r, 0, sizeof(*r));      /* state FREE */
}

static void fail(req_t *r, const char *what)
{
    DWORD e = GetLastError();
    /* the common WinHTTP errors, in words; the number for the rest */
    const char *why = NULL;
    switch (e) {
    case ERROR_WINHTTP_TIMEOUT:            why = "timed out"; break;
    case ERROR_WINHTTP_NAME_NOT_RESOLVED:  why = "could not find the server"; break;
    case ERROR_WINHTTP_CANNOT_CONNECT:     why = "could not connect"; break;
    case ERROR_WINHTTP_CONNECTION_ERROR:   why = "the connection dropped"; break;
    case ERROR_WINHTTP_SECURE_FAILURE:     why = "the server's certificate was not accepted"; break;
    case ERROR_WINHTTP_OPERATION_CANCELLED: why = "cancelled"; break;
    }
    if (why)
        snprintf(r->err, sizeof(r->err), "%s: %s", what, why);
    else
        snprintf(r->err, sizeof(r->err), "%s: winhttp error %lu", what,
                 (unsigned long)e);
}

static DWORD WINAPI worker(LPVOID arg)
{
    req_t *r = arg;
    HINTERNET ses = NULL, con = NULL, req = NULL;
    URL_COMPONENTS u;
    wchar_t host[256], path[2048];

    memset(&u, 0, sizeof(u));
    u.dwStructSize = sizeof(u);
    u.lpszHostName = host;  u.dwHostNameLength = 256;
    u.lpszUrlPath = path;   u.dwUrlPathLength = 2048;
    u.dwExtraInfoLength = (DWORD)-1;      /* keep the query with the path */
    if (!WinHttpCrackUrl(r->url, 0, 0, &u)) { fail(r, "bad url"); goto out; }
    /* the query string, if any, follows the path in the same buffer */
    if (u.lpszExtraInfo && u.dwExtraInfoLength) {
        size_t pl = u.dwUrlPathLength;
        size_t el = u.dwExtraInfoLength;
        if (pl + el < 2048) {
            memmove(path + pl, u.lpszExtraInfo, el * sizeof(wchar_t));
            path[pl + el] = 0;
        }
    }

    ses = WinHttpOpen(L"Tulip2", WINHTTP_ACCESS_TYPE_DEFAULT_PROXY,
                      WINHTTP_NO_PROXY_NAME, WINHTTP_NO_PROXY_BYPASS, 0);
    if (!ses) { fail(r, "open"); goto out; }
    WinHttpSetTimeouts(ses, r->timeout_ms, r->timeout_ms, r->timeout_ms,
                       r->timeout_ms);
    con = WinHttpConnect(ses, host, u.nPort, 0);
    if (!con) { fail(r, "connect"); goto out; }
    req = WinHttpOpenRequest(con, r->method, path, NULL, WINHTTP_NO_REFERER,
                             WINHTTP_DEFAULT_ACCEPT_TYPES,
                             u.nScheme == INTERNET_SCHEME_HTTPS
                                 ? WINHTTP_FLAG_SECURE : 0);
    if (!req) { fail(r, "request"); goto out; }
    if (!WinHttpSendRequest(req,
                            r->headers && r->headers[0] ? r->headers
                                                        : WINHTTP_NO_ADDITIONAL_HEADERS,
                            (DWORD)-1L,
                            r->body_len ? r->body : WINHTTP_NO_REQUEST_DATA,
                            r->body_len, r->body_len, 0)) {
        fail(r, "send"); goto out;
    }
    if (r->cancel) goto out;
    if (!WinHttpReceiveResponse(req, NULL)) { fail(r, "response"); goto out; }

    DWORD code = 0, sz = sizeof(code);
    WinHttpQueryHeaders(req, WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER,
                        WINHTTP_HEADER_NAME_BY_INDEX, &code, &sz,
                        WINHTTP_NO_HEADER_INDEX);
    r->status = (int)code;

    DWORD clen = 0;
    sz = sizeof(clen);
    if (WinHttpQueryHeaders(req, WINHTTP_QUERY_CONTENT_LENGTH | WINHTTP_QUERY_FLAG_NUMBER,
                            WINHTTP_HEADER_NAME_BY_INDEX, &clen, &sz,
                            WINHTTP_NO_HEADER_INDEX))
        r->total = clen;

    wchar_t wct[128];
    sz = sizeof(wct);
    if (WinHttpQueryHeaders(req, WINHTTP_QUERY_CONTENT_TYPE,
                            WINHTTP_HEADER_NAME_BY_INDEX, wct, &sz,
                            WINHTTP_NO_HEADER_INDEX))
        WideCharToMultiByte(CP_UTF8, 0, wct, -1, r->ctype, sizeof(r->ctype),
                            NULL, NULL);

    for (;;) {
        if (r->cancel) goto out;
        DWORD avail = 0;
        if (!WinHttpQueryDataAvailable(req, &avail)) { fail(r, "body"); goto out; }
        if (avail == 0) break;
        if (r->len + avail > r->cap) {
            size_t cap = r->cap ? r->cap * 2 : 65536;
            while (cap < r->len + avail) cap *= 2;
            char *d = realloc(r->data, cap);
            if (!d) { strcpy(r->err, "body: out of memory"); goto out; }
            r->data = d;
            r->cap = cap;
        }
        DWORD n = 0;
        if (!WinHttpReadData(req, r->data + r->len, avail, &n)) {
            fail(r, "body"); goto out;
        }
        if (n == 0) break;
        r->len += n;
        r->got = (LONG64)r->len;
    }

out:
    if (req) WinHttpCloseHandle(req);
    if (con) WinHttpCloseHandle(con);
    if (ses) WinHttpCloseHandle(ses);
    /* RUNNING -> DONE; if the VM gave up on it meanwhile (ORPHANED), this
     * thread is the last one holding the slot and frees it */
    if (InterlockedCompareExchange(&r->state, DONE, RUNNING) == ORPHANED) {
        HANDLE t = r->thread;
        r->thread = NULL;
        release(r);
        CloseHandle(t);
    }
    return 0;
}

static req_t *slot(mp_obj_t id_in)
{
    mp_int_t i = mp_obj_get_int(id_in);
    if (i < 0 || i >= MAX_REQ || reqs[i].state == FREE)
        mp_raise_ValueError(MP_ERROR_TEXT("no such request"));
    return &reqs[i];
}

static mp_obj_t winhttp_start(size_t n_args, const mp_obj_t *args)
{
    int i;
    for (i = 0; i < MAX_REQ; i++)
        if (reqs[i].state == FREE) break;
    if (i == MAX_REQ)
        mp_raise_OSError(MP_EBUSY);
    req_t *r = &reqs[i];
    memset(r, 0, sizeof(*r));
    r->method = widen(mp_obj_str_get_str(args[0]));
    r->url = widen(mp_obj_str_get_str(args[1]));
    r->headers = widen(mp_obj_str_get_str(args[2]));
    if (args[3] != mp_const_none) {
        mp_buffer_info_t b;
        mp_get_buffer_raise(args[3], &b, MP_BUFFER_READ);
        r->body = malloc(b.len ? b.len : 1);
        if (r->body) memcpy(r->body, b.buf, b.len);
        r->body_len = (DWORD)b.len;
    }
    r->timeout_ms = (DWORD)mp_obj_get_int(args[4]);
    r->total = -1;
    r->state = RUNNING;
    r->thread = CreateThread(NULL, 0, worker, r, 0, NULL);
    if (!r->thread) {
        release(r);
        mp_raise_OSError(MP_ENOMEM);
    }
    return MP_OBJ_NEW_SMALL_INT(i);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(winhttp_start_obj, 5, 5, winhttp_start);

static mp_obj_t winhttp_poll(mp_obj_t id_in)
{
    req_t *r = slot(id_in);
    if (r->state != DONE)
        return mp_const_none;
    WaitForSingleObject(r->thread, INFINITE);    /* it has returned already */
    mp_obj_t t[5] = {
        MP_OBJ_NEW_SMALL_INT(r->status),
        mp_obj_new_str(r->ctype, strlen(r->ctype)),
        mp_obj_new_int_from_ll(r->total),
        mp_obj_new_bytes((const byte *)(r->data ? r->data : ""), r->len),
        r->err[0] ? mp_obj_new_str(r->err, strlen(r->err)) : mp_const_none,
    };
    release(r);
    return mp_obj_new_tuple(5, t);
}
static MP_DEFINE_CONST_FUN_OBJ_1(winhttp_poll_obj, winhttp_poll);

static mp_obj_t winhttp_progress(mp_obj_t id_in)
{
    req_t *r = slot(id_in);
    mp_obj_t t[2] = {mp_obj_new_int_from_ll(r->got),
                     mp_obj_new_int_from_ll(r->total)};
    return mp_obj_new_tuple(2, t);
}
static MP_DEFINE_CONST_FUN_OBJ_1(winhttp_progress_obj, winhttp_progress);

static mp_obj_t winhttp_cancel(mp_obj_t id_in)
{
    mp_int_t i = mp_obj_get_int(id_in);
    if (i < 0 || i >= MAX_REQ) return mp_const_none;
    req_t *r = &reqs[i];
    r->cancel = 1;
    if (InterlockedCompareExchange(&r->state, ORPHANED, RUNNING) == DONE)
        release(r);        /* it had already finished: nothing will free it */
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(winhttp_cancel_obj, winhttp_cancel);

static const mp_rom_map_elem_t winhttp_globals_table[] = {
    {MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_c_winhttp)},
    {MP_ROM_QSTR(MP_QSTR_start), MP_ROM_PTR(&winhttp_start_obj)},
    {MP_ROM_QSTR(MP_QSTR_poll), MP_ROM_PTR(&winhttp_poll_obj)},
    {MP_ROM_QSTR(MP_QSTR_progress), MP_ROM_PTR(&winhttp_progress_obj)},
    {MP_ROM_QSTR(MP_QSTR_cancel), MP_ROM_PTR(&winhttp_cancel_obj)},
};
static MP_DEFINE_CONST_DICT(winhttp_globals, winhttp_globals_table);

const mp_obj_module_t c_winhttp_module = {
    .base = {&mp_type_module},
    .globals = (mp_obj_dict_t *)&winhttp_globals,
};

MP_REGISTER_MODULE(MP_QSTR_c_winhttp, c_winhttp_module);
