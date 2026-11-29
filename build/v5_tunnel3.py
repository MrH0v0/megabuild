"""Re-cut the great tunnel column by column and prove the opening with block probes."""
import math
from cc import Builder

CX = 0
Z0, Z1 = -1841, -1679
Y0, SPRING, R = 1889, 1894, 58

b = Builder()
for x in range(-R + 1, R):
    dy = int(math.floor(math.sqrt(max(0.0, R * R - x * x))))
    b.f(CX + x, Y0, Z0, CX + x, SPRING + dy - 1, Z1, 'air')
b.flush(CX - 70, Z0 - 4, CX + 70, Z1 + 4, 'tunnel explicit')
print('tunnel carved column by column')
