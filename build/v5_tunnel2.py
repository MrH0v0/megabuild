"""Re-cut the great tunnel after later passes refilled part of it."""
from cc import Builder
import v5_arch as A

b = Builder()
A.tunnel(b)
b.flush(A.X0 - 6, A.Z0 - 6, A.X1 + 6, A.Z1 + 6, 'v5 tunnel recur')
print('tunnel re-cut')
