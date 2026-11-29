"""v5 stage B2 — break up the portal monolith: north setback, articulated faces,
and the secondary arch under the great one (the reference's II-level arch).

Run:  python build/v5_arch2.py
"""
import math

from cc import Builder, Q, QS, QC, QP, QW, SB, SC, BG, GO, QSL
from v5_mass import CX, CZ, BANDS
from v5_arch import Z0, Z1, X0, X1, Y_BASE, Y_DECK, SPRING, R_OPEN, Y_TOP


def north_setback(b):
    """Step the north half back to a roof terrace; the vault keeps its cover."""
    y_top_north = 2010
    b.f(X0 - 2, y_top_north + 1, Z0 - 2, X1 + 2, Y_TOP, CZ - 10, 'air')
    b.f(X0 - 2, y_top_north + 1, Z0 - 3, X1 + 2, y_top_north + 2, CZ - 11, QC)
    b.f(X0 - 1, y_top_north, Z0 - 2, X1 + 1, y_top_north, CZ - 11, QS)
    for px in (X0, X1):
        b.f(px, y_top_north + 2, Z0 - 3, px, y_top_north + 9, Z0 - 3, QP)
        b.s(px, y_top_north + 10, Z0 - 3, GO)


def articulate(b):
    """Pilasters, window bands and cornices on the faces the monolith showed."""
    face_z = Z0 - 1
    for x in range(X0 + 4, X1 - 1, 7):
        b.f(x, Y_BASE + 6, face_z, x, 2002, face_z, QP)
        b.f(x + 2, Y_BASE + 14, face_z, x + 3, Y_BASE + 24, face_z, BG)
        b.f(x + 2, Y_BASE + 34, face_z, x + 3, Y_BASE + 44, face_z, BG)
    b.f(X0, 2003, face_z, X1, 2004, face_z, QC)
    b.f(X0, Y_BASE + 6, face_z, X1, Y_BASE + 7, face_z, QC)
    for x in (X0 - 1, X1 + 1):
        for z in range(Z0 + 4, CZ - 26, 7):
            b.f(x, Y_BASE + 6, z, x, 2002, z, QP)
        for z in range(CZ - 22, Z1 - 2, 7):
            b.f(x, Y_BASE + 6, z, x, Y_BASE + 142, z, QP)
        b.f(x, Y_BASE + 6, Z0, x, Y_BASE + 7, Z1, QC)
        b.f(x, Y_BASE + 143, Z0 + 4, x, Y_BASE + 144, Z1 - 2, QC)


def secondary_arch(b):
    """A smaller arch punched through the podium directly under the great one."""
    r = 22
    spring = Y_BASE + 4
    for x in range(-r, r + 1):
        dy = int(math.floor(math.sqrt(max(0.0, r * r - x * x))))
        b.f(CX + x, Y_BASE + 1, Z0 - 2, CX + x, spring + dy, Z1 + 2, 'air')
        b.f(CX + x, spring + dy + 1, Z0 - 2, CX + x, spring + dy + 1, Z1 + 2, QC)
    # archivolt on the south face
    for i, (rin, rout, out) in enumerate(((r, r + 3, 1), (r + 3, r + 7, 2))):
        for x in range(-rout, rout + 1):
            y0 = spring + int(math.floor(math.sqrt(max(0.0, rin * rin - x * x)))) if abs(x) < rin else spring
            y1 = spring + int(math.floor(math.sqrt(max(0.0, rout * rout - x * x))))
            if y1 > y0:
                b.f(CX + x, y0, Z1 + 2 + out, CX + x, y1, Z1 + 2 + out, (QC, QW)[i])
    b.f(CX - 2, spring + r - 1, Z1 + 4, CX + 2, spring + r + 3, Z1 + 4, GO)
    # pave the lower passage
    b.f(CX - r, Y_BASE, Z0 - 2, CX + r, Y_BASE, Z1 + 2, QSL)


def main():
    b = Builder()
    north_setback(b)
    articulate(b)
    secondary_arch(b)
    b.flush(X0 - 30, Z0 - 20, X1 + 30, Z1 + 20, 'v5 arch2')
    print('v5 arch2 done')


if __name__ == '__main__':
    main()
