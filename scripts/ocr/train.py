"""Teaches the recogniser of picture subtitles on made-up lines; nothing from films is used. See README.md.

  python scripts/ocr/train.py --words FOLDER --fonts FOLDER --out letters.npz [--start older.npz] [--steps 14000] [--minutes 180]
  python scripts/ocr/train.py --pack letters.npz trackforge_core/ocr/letters.npz        # smaller numbers for the program
"""
import argparse
import multiprocessing as mp
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
WIDTHS = (96, 160, 240, 336, 448)
LINES, LONGEST = 32, 48                      # lines taught at once; letters of the longest one


def feed(q, seed, most, words, fonts):
    """Draws lines and sends them in groups of about the same width."""
    sys.path.insert(0, HERE)
    import draw
    import text
    d = draw.Drawer(text.Words(words), fonts, seed)
    code = {c: i + 1 for i, c in enumerate(text.ALPHABET)}
    shelf = {w: [] for w in WIDTHS}
    while True:
        s = d.sample(int(most.value))
        if s is None:
            continue
        x, lab = s[0], [code[c] for c in s[1]]
        w = next((w for w in WIDTHS if x.shape[1] <= w), None)
        need = len(lab) + sum(a == b for a, b in zip(lab, lab[1:]))
        if w is None or not lab or need > (x.shape[1] + 1) // 2 - 1 or len(lab) > LONGEST:
            continue
        shelf[w].append((x, lab))
        if len(shelf[w]) == LINES:
            X, Y, n = np.zeros((LINES, x.shape[0], w), np.float32), np.zeros((LINES, LONGEST), np.int32), np.zeros((LINES, 2), np.int32)
            for i, (x, lab) in enumerate(shelf[w]):
                X[i, :, :x.shape[1]], Y[i, :len(lab)], n[i] = x, lab, (x.shape[1], len(lab))
            shelf[w] = []
            q.put((X, Y, n))


def decode(y, alphabet):
    out = []
    for row in np.asarray(y).argmax(-1):
        out.append("".join(alphabet[c - 1] for i, c in enumerate(row) if c and (i == 0 or c != row[i - 1])))
    return out


def distance(a, b):
    d = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        last, d[0] = d[0], i
        for k, y in enumerate(b, 1):
            last, d[k] = d[k], min(d[k] + 1, d[k - 1] + 1, last + (x != y))
    return d[-1]


def save(path, p, alphabet, kind=np.float32):
    np.savez_compressed(path + ".tmp.npz", alphabet=np.array(alphabet), **{k: np.asarray(v).astype(kind) for k, v in p.items()})
    os.replace(path + ".tmp.npz", path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--words")
    ap.add_argument("--fonts", default="")
    ap.add_argument("--out", default="letters.npz")
    ap.add_argument("--start")
    ap.add_argument("--steps", type=int, default=14000)
    ap.add_argument("--minutes", type=float, default=1e9)
    ap.add_argument("--rate", type=float, default=2e-3)
    ap.add_argument("--feeders", type=int, default=1)
    ap.add_argument("--pack", nargs=2)
    a = ap.parse_args()
    sys.path.insert(0, HERE)
    if a.pack:
        with np.load(a.pack[0]) as f:
            save(a.pack[1], {k: f[k] for k in f.files if k != "alphabet"}, str(f["alphabet"]), np.float16)
        print(a.pack[1], os.path.getsize(a.pack[1]), "bytes")
        return
    import jax
    import jax.numpy as jnp
    import model
    import optax
    import text
    if a.start:
        with np.load(a.start) as f:
            assert str(f["alphabet"]) == text.ALPHABET
            p = {k: jnp.asarray(f[k], jnp.float32) for k in f.files if k != "alphabet"}
    else:
        p = model.init(jax.random.PRNGKey(1), len(text.ALPHABET))
    print("values", sum(int(np.prod(v.shape)) for v in p.values()), flush=True)
    opt = optax.chain(optax.clip_by_global_norm(3.0), optax.adamw(optax.warmup_cosine_decay_schedule(1e-4, a.rate, 200, a.steps, a.rate / 50), weight_decay=1e-5))
    state, calm = opt.init(p), p                              # calm: the values averaged over the last steps, they read better than any single ones

    def loss(p, x, y, n, key):
        z = model.forward(p, x, key)
        pad = (jnp.arange(z.shape[1])[None] >= (n[:, :1] + 1) // 2).astype(jnp.float32)
        lp = (jnp.arange(y.shape[1])[None] >= n[:, 1:]).astype(jnp.float32)
        return (optax.ctc_loss(z, pad, y, lp) / jnp.maximum(1, n[:, 1])).mean()

    @jax.jit
    def step(p, calm, state, x, y, n, key, keep):
        v, g = jax.value_and_grad(loss)(p, x, y, n, key)
        u, state = opt.update(g, state, p)
        p = optax.apply_updates(p, u)
        return p, jax.tree_util.tree_map(lambda c, q: keep * c + (1 - keep) * q, calm, p), state, v
    fwd = jax.jit(model.forward)
    ctx = mp.get_context("spawn")
    q, most = ctx.Queue(16), ctx.Value("i", 34 if a.start else 12)
    workers = [ctx.Process(target=feed, args=(q, 1000 * i + int(time.time()) % 1000, most, a.words, a.fonts), daemon=True) for i in range(a.feeders)]
    for w in workers:
        w.start()
    t0, hist, key = time.time(), [], jax.random.PRNGKey(int(time.time()))
    for i in range(a.steps):
        if i == 900:
            most.value = 34                                  # short lines first
        x, y, n = q.get()
        key, k = jax.random.split(key)
        p, calm, state, v = step(p, calm, state, x, y, n, k, min(0.999, (i + 1) / (i + 20)))
        hist.append(float(v))
        if i % 250 == 249 or i == 20:
            wrong, letters = [0, 0], 0
            for _ in range(6):
                x, y, n = q.get()
                for j, values in enumerate((p, calm)):
                    for s, lab, m in zip(decode(fwd(values, x), text.ALPHABET), y, n):
                        want = "".join(text.ALPHABET[t - 1] for t in lab[:m[1]])
                        wrong[j] += distance(s, want)
                        letters += len(want) * (j == 0)
            print(f"{i + 1} {time.time() - t0:.0f} s, loss {np.mean(hist[-250:]):.3f}, letters wrong {100 * wrong[0] / letters:.2f} %, averaged {100 * wrong[1] / letters:.2f} %  {s!r} = {want!r}", flush=True)
            save(a.out, calm, text.ALPHABET)
        if time.time() - t0 > a.minutes * 60:
            break
    save(a.out, calm, text.ALPHABET)
    for w in workers:
        w.terminate()


if __name__ == "__main__":
    main()
