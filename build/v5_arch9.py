"""v5 stage I — cut the portal back to a screen: 62 deep above the deck instead of 160."""
from cc import Builder, Q, QS, QC, QP
from v5_mass import CX, CZ
from v5_arch import Z0, Z1, X0, X1, Y_DECK, Y_TOP

b = Builder()
# remove everything above the deck north of the screen plane
b.f(X0 - 2, Y_DECK + 1, Z0 - 2, X1 + 2, Y_TOP, CZ + 56, 'air')
# new north face of the screen: pilasters + cornice so it is not a cut
for x in range(X0 + 6, X1 - 4, 9):
    b.f(x, Y_DECK + 2, CZ + 57, x, 2010, CZ + 57, QP)
b.f(X0 + 2, 2011, CZ + 57, X1 - 2, 2012, CZ + 58, QC)
b.f(X0 + 2, Y_DECK + 1, CZ + 57, X1 - 2, Y_DECK + 2, CZ + 58, QC)
# crown the new thin top
b.f(X0 + 4, Y_TOP, CZ + 57, X1 - 4, Y_TOP, Z1 - 2, QS)
b.flush(X0 - 10, Z0 - 10, X1 + 10, Z1 + 10, 'v5 portal screen')
print('v5 portal screen done')
