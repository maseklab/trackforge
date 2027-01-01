"""The recogniser: pictures of lines → letters. A small network (four convolutions, a dense layer, one recurrent layer in both directions)
computed with numpy only; its values are in letters.npz. How it was taught: scripts/ocr."""
import os

import numpy as np

STRIDES = ((1, 1), (2, 2), (2, 1), (2, 1))
STEP = 2                                     # columns of the picture for one step of the result
BATCH = 24                                   # lines computed at once


def _sigmoid(x):
    return 1.0 / (1.0 + np.exp(-np.clip(x, -40, 40)))


class Net:
    def __init__(self, path=None):
        with np.load(path or os.path.join(os.path.dirname(os.path.abspath(__file__)), "letters.npz"), allow_pickle=False) as f:
            self.p = {k: f[k].astype(np.float32) for k in f.files if k != "alphabet"}
            self.alphabet = str(f["alphabet"])
        self.gru = len(self.p["fu"])

    def _convolve(self, x, n):
        w, (sy, sx) = self.p[f"c{n}"], STRIDES[n]
        b, h, t, c = x.shape
        pad = np.zeros((b, h + 2, t + 2, c), np.float32)
        pad[:, 1:-1, 1:-1] = x
        oh, ot = (h - 1) // sy + 1, (t - 1) // sx + 1
        y = np.zeros((b * oh * ot, w.shape[3]), np.float32)
        for i in range(3):
            for k in range(3):
                y += pad[:, i:i + h:sy, k:k + t:sx].reshape(-1, c) @ w[i, k]
        y += self.p[f"cb{n}"]
        return np.maximum(y, 0, out=y).reshape(b, oh, ot, -1)

    def _recurrent(self, x, side, back):
        p, g = self.p, self.gru
        a = x @ p[side + "w"] + p[side + "b"]
        u, h = p[side + "u"], np.zeros((len(x), g), np.float32)
        gates, new = u[:, :2 * g], u[:, 2 * g:]
        out = np.zeros(x.shape[:2] + (g,), np.float32)
        for t in range(x.shape[1] - 1, -1, -1) if back else range(x.shape[1]):
            rz = _sigmoid(a[:, t, :2 * g] + h @ gates)
            z = rz[:, g:]
            n = np.tanh(a[:, t, 2 * g:] + (rz[:, :g] * h) @ new)
            h = z * h + (1 - z) * n
            out[:, t] = h
        return out

    def forward(self, x):
        """x: (lines, 36, width) → probabilities (lines, width / 2, letters + 1); number 0 = nothing new."""
        y = x[..., None].astype(np.float32)
        for n in range(len(STRIDES)):
            y = self._convolve(y, n)
        y = y.transpose(0, 2, 1, 3).reshape(y.shape[0], y.shape[2], -1)
        y = np.maximum(y @ self.p["d"] + self.p["db"], 0)
        y = np.concatenate([self._recurrent(y, "f", False), self._recurrent(y, "b", True)], axis=-1) @ self.p["o"] + self.p["ob"]
        y -= y.max(axis=-1, keepdims=True)
        y = np.exp(y)
        return y / y.sum(axis=-1, keepdims=True)

    def read(self, rows, check=None, likely=None):
        """[(text, [how sure of every letter 0 … 1], [column where it was seen])] of pictures of lines (36, width). likely: how likely every
        letter of the alphabet is in the language (words.weights)."""
        prior = None if likely is None else np.concatenate([[1.0], likely]).astype(np.float32)
        out = [("", [], [])] * len(rows)
        order = sorted(range(len(rows)), key=lambda i: rows[i].shape[1])
        for at in range(0, len(order), BATCH):
            if check:
                check()
            some = order[at:at + BATCH]
            x = np.zeros((len(some), rows[some[0]].shape[0], (max(rows[i].shape[1] for i in some) + 7) // 8 * 8), np.float32)
            for k, i in enumerate(some):
                x[k, :, :rows[i].shape[1]] = rows[i]
            y = self.forward(x)
            if prior is not None:
                y *= prior
                y /= y.sum(axis=-1, keepdims=True)
            for i, p in zip(some, y):
                out[i] = self.letters(p[:(rows[i].shape[1] + 1) // STEP])
        return out

    def letters(self, p):
        best = p.argmax(axis=1)
        text, sure, cols, k = [], [], [], 0
        while k < len(best):
            n = k + 1
            while n < len(best) and best[n] == best[k]:
                n += 1
            if best[k]:
                v = p[k:n, best[k]]
                text.append(self.alphabet[best[k] - 1])
                sure.append(float(v.max()))
                cols.append((k + int(v.argmax())) * STEP)
            k = n
        return "".join(text), sure, cols
