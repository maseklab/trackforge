"""The recogniser for teaching (JAX). trackforge_core/ocr/net.py computes the same network with numpy only."""
import jax
import jax.numpy as jnp
import numpy as np

CHANNELS = (16, 24, 40, 56)                  # of the four convolutions
DENSE, GRU = 112, 88
STRIDES = ((1, 1), (2, 2), (2, 1), (2, 1))


def init(key, letters, height=36):
    p, k = {}, iter(jax.random.split(key, 40))
    last, rows = 1, height
    for n, c in enumerate(CHANNELS):
        p[f"c{n}"] = jax.random.normal(next(k), (3, 3, last, c)) * np.sqrt(2 / (9 * last))
        p[f"cb{n}"] = jnp.zeros(c)
        last, rows = c, (rows - 1) // STRIDES[n][0] + 1
    p["d"] = jax.random.normal(next(k), (rows * last, DENSE)) * np.sqrt(2 / (rows * last))
    p["db"] = jnp.zeros(DENSE)
    for s in "fb":                                           # the recurrent layer forwards and backwards
        p[s + "w"] = jax.random.normal(next(k), (DENSE, 3 * GRU)) * np.sqrt(1 / DENSE)
        p[s + "u"] = jnp.concatenate([jnp.linalg.qr(jax.random.normal(next(k), (GRU, GRU)))[0] for _ in range(3)], axis=1)
        p[s + "b"] = jnp.zeros(3 * GRU)
    p["o"] = jax.random.normal(next(k), (2 * GRU, letters + 1)) * np.sqrt(1 / (2 * GRU))
    p["ob"] = jnp.zeros(letters + 1)
    return p


def recurrent(x, w, u, b, back):
    a = x @ w + b

    def step(h, a):
        r = jax.nn.sigmoid(a[:, :GRU] + h @ u[:, :GRU])
        z = jax.nn.sigmoid(a[:, GRU:2 * GRU] + h @ u[:, GRU:2 * GRU])
        n = jnp.tanh(a[:, 2 * GRU:] + (r * h) @ u[:, 2 * GRU:])
        h = z * h + (1 - z) * n
        return h, h
    _, out = jax.lax.scan(step, jnp.zeros((x.shape[0], GRU), x.dtype), a.transpose(1, 0, 2), reverse=back)
    return out.transpose(1, 0, 2)


def forward(p, x, drop=None):
    """x: (lines, height, width) → (lines, width / 2, letters + 1) before the softmax."""
    h = x[..., None]
    for n in range(len(CHANNELS)):
        h = jax.lax.conv_general_dilated(h, p[f"c{n}"], STRIDES[n], ((1, 1), (1, 1)), dimension_numbers=("NHWC", "HWIO", "NHWC"))
        h = jax.nn.relu(h + p[f"cb{n}"])
    h = h.transpose(0, 2, 1, 3).reshape(h.shape[0], h.shape[2], -1)
    h = jax.nn.relu(h @ p["d"] + p["db"])
    if drop is not None:
        h = h * jax.random.bernoulli(drop, 0.9, h.shape) / 0.9
    h = jnp.concatenate([recurrent(h, p["fw"], p["fu"], p["fb"], False), recurrent(h, p["bw"], p["bu"], p["bb"], True)], axis=-1)
    return h @ p["o"] + p["ob"]
