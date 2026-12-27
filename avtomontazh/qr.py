# -*- coding: utf-8 -*-
"""Маленький генератор QR-коду (байтовий режим, рівень корекції M, версії 1–10) — без сторонніх бібліотек.
Потрібен, щоб телефон міг відкрити пульт програми, просто навівши камеру."""
MODULE_VERSION = "111"

# (усього кодових слів, слів корекції на блок, [(кількість блоків, слів даних у блоці), ...]) — рівень M
_M = {1: (26, 10, [(1, 16)]), 2: (44, 16, [(1, 28)]), 3: (70, 26, [(1, 44)]), 4: (100, 18, [(2, 32)]),
      5: (134, 24, [(2, 43)]), 6: (172, 16, [(4, 27)]), 7: (196, 18, [(4, 31)]),
      8: (242, 22, [(2, 38), (2, 39)]), 9: (292, 22, [(3, 36), (2, 37)]), 10: (346, 26, [(4, 43), (1, 44)])}
_ALIGN = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34], 7: [6, 22, 38], 8: [6, 24, 42],
          9: [6, 26, 46], 10: [6, 28, 50]}

_EXP, _LOG = [0] * 512, [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _gmul(a, b):
    return 0 if a == 0 or b == 0 else _EXP[_LOG[a] + _LOG[b]]


def _rs(data, n):
    gen = [1]
    for i in range(n):
        ng = [0] * (len(gen) + 1)
        for j, g in enumerate(gen):
            ng[j] ^= g
            ng[j + 1] ^= _gmul(g, _EXP[i])
        gen = ng
    rem = list(data) + [0] * n
    for i in range(len(data)):
        c = rem[i]
        if c:
            for j in range(1, len(gen)):
                rem[i + j] ^= _gmul(gen[j], c)
    return rem[len(data):]


def _bch(v, poly, bits):
    x = v << bits
    top = poly.bit_length()
    while x.bit_length() >= top:
        x ^= poly << (x.bit_length() - top)
    return x


def qr_matrix(text):
    data = text.encode("utf-8")
    ver = next((v for v in range(1, 11)
                if sum(c * d for c, d in _M[v][2]) * 8 >= 4 + (8 if v < 10 else 16) + len(data) * 8), None)
    if ver is None:
        raise ValueError("Задовгий текст для QR")
    total, ecn, groups = _M[ver]
    cap = sum(c * d for c, d in groups)
    bits = [0, 1, 0, 0]
    cnt = 8 if ver < 10 else 16
    bits += [(len(data) >> i) & 1 for i in range(cnt - 1, -1, -1)]
    for b in data:
        bits += [(b >> i) & 1 for i in range(7, -1, -1)]
    bits += [0] * min(4, cap * 8 - len(bits))
    bits += [0] * (-len(bits) % 8)
    words = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    k = 0
    while len(words) < cap:
        words.append((0xEC, 0x11)[k % 2])
        k += 1
    # блоки, корекція, перемежування
    blocks, k = [], 0
    for c, d in groups:
        for _ in range(c):
            blocks.append(words[k:k + d])
            k += d
    ecs = [_rs(b, ecn) for b in blocks]
    final = []
    for i in range(max(len(b) for b in blocks)):
        final += [b[i] for b in blocks if i < len(b)]
    for i in range(ecn):
        final += [e[i] for e in ecs]
    assert len(final) == total
    n = ver * 4 + 17
    M = [[None] * n for _ in range(n)]

    def finder(r, c):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                rr, cc = r + dr, c + dc
                if 0 <= rr < n and 0 <= cc < n:
                    on = 0 <= dr <= 6 and 0 <= dc <= 6 and (dr in (0, 6) or dc in (0, 6) or (2 <= dr <= 4 and 2 <= dc <= 4))
                    M[rr][cc] = 1 if on else 0
    finder(0, 0)
    finder(0, n - 7)
    finder(n - 7, 0)
    for i in range(8, n - 8):
        M[6][i] = M[i][6] = 1 if i % 2 == 0 else 0
    al = _ALIGN[ver]
    for r in al:
        for c in al:
            if (r, c) in ((al[0], al[0]), (al[0], al[-1]), (al[-1], al[0])):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    M[r + dr][c + dc] = 1 if max(abs(dr), abs(dc)) != 1 else 0
    M[n - 8][8] = 1                                    # темний модуль
    reserved = [[v is not None for v in row] for row in M]
    for i in range(9):                                 # місце для формату
        if i < n:
            reserved[8][i] = reserved[i][8] = True
    for i in range(8):
        reserved[8][n - 1 - i] = reserved[n - 1 - i][8] = True
    if ver >= 7:
        for i in range(6):
            for j in range(3):
                reserved[i][n - 11 + j] = reserved[n - 11 + j][i] = True
    # розкладаємо біти зигзагом
    bitstream = []
    for w in final:
        bitstream += [(w >> i) & 1 for i in range(7, -1, -1)]
    idx = 0
    col = n - 1
    up = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(n - 1, -1, -1) if up else range(n)
        for r in rows:
            for c in (col, col - 1):
                if not reserved[r][c]:
                    M[r][c] = bitstream[idx] if idx < len(bitstream) else 0
                    idx += 1
        up = not up
        col -= 2
    masks = [lambda r, c: (r + c) % 2 == 0, lambda r, c: r % 2 == 0, lambda r, c: c % 3 == 0,
             lambda r, c: (r + c) % 3 == 0, lambda r, c: (r // 2 + c // 3) % 2 == 0,
             lambda r, c: (r * c) % 2 + (r * c) % 3 == 0, lambda r, c: ((r * c) % 2 + (r * c) % 3) % 2 == 0,
             lambda r, c: ((r + c) % 2 + (r * c) % 3) % 2 == 0]

    def with_mask(m):
        A = [row[:] for row in M]
        f = masks[m]
        for r in range(n):
            for c in range(n):
                if not reserved[r][c] and f(r, c):
                    A[r][c] ^= 1
        fmt = _bch((0b00 << 3) | m, 0b10100110111, 10) | (((0b00 << 3) | m) << 10)
        fmt ^= 0b101010000010010
        fb = [(fmt >> i) & 1 for i in range(15)]       # fb[0] — молодший біт
        for i in range(15):
            b = fb[i]
            # навколо лівого верхнього шукача
            if i < 6:
                A[i][8] = b
            elif i < 8:
                A[i + 1][8] = b
            else:
                A[8][14 - i if i > 8 else 7] = b
            # копія: праворуч угорі та ліворуч унизу
            if i < 8:
                A[8][n - 1 - i] = b
            else:
                A[n - 15 + i][8] = b
        A[n - 8][8] = 1
        if ver >= 7:
            vb = _bch(ver, 0b1111100100101, 12) | (ver << 12)
            for i in range(18):
                b = (vb >> i) & 1
                A[i // 3][n - 11 + i % 3] = b
                A[n - 11 + i % 3][i // 3] = b
        return A

    def penalty(A):
        p = 0
        for line in A + [list(x) for x in zip(*A)]:
            run, prev = 0, None
            for v in line:
                if v == prev:
                    run += 1
                else:
                    if run >= 5:
                        p += run - 2
                    run, prev = 1, v
            if run >= 5:
                p += run - 2
            s = "".join(map(str, line))
            p += 40 * (s.count("10111010000") + s.count("00001011101"))
        for r in range(n - 1):
            for c in range(n - 1):
                if A[r][c] == A[r + 1][c] == A[r][c + 1] == A[r + 1][c + 1]:
                    p += 3
        dark = sum(map(sum, A))
        p += abs(dark * 100 // (n * n) - 50) // 5 * 10
        return p

    return min((with_mask(m) for m in range(8)), key=penalty)


def qr_svg(text, px=6, border=4):
    M = qr_matrix(text)
    n = len(M)
    s = (n + 2 * border) * px
    rects = "".join(f'<rect x="{(c + border) * px}" y="{(r + border) * px}" width="{px}" height="{px}"/>'
                    for r in range(n) for c in range(n) if M[r][c])
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{s}" height="{s}" viewBox="0 0 {s} {s}" shape-rendering="crispEdges">'
            f'<rect width="{s}" height="{s}" fill="#fff"/><g fill="#000">{rects}</g></svg>')
