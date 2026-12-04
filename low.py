import matplotlib.pyplot as plt
import numpy as np

plt.figure(figsize=(8, 6))
x = np.linspace(0, 10, 100)
slopes = [0.1, 0.2, 0.3, 0.4, 0.5]

for k in slopes:
    y = k * x
    plt.plot(x, y, label=f"k = {k}")

plt.xlabel("x")
plt.ylabel("y")
plt.title("斜率 0.1 ~ 0.5（步长 0.1）线段")
plt.legend()
plt.grid(True, alpha=0.3)
plt.axhline(y=0, color="k", lw=0.5)
plt.axvline(x=0, color="k", lw=0.5)
plt.show()