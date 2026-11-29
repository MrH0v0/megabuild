"""Rebuild the twin towers that the fabric sweep removes each time."""
from cc import Builder
import v5_arch as A

b = Builder()
A.towers(b)
b.flush(-160, -1900, 160, -1600, 'v5 towers')
print('towers rebuilt')
