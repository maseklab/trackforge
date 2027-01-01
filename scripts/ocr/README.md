# How TrackForge learned to read picture subtitles

`trackforge_core/ocr` reads the pictures of Blu-ray (PGS) and DVD (VobSub) subtitles with a small network that runs on numpy alone. Its
values are in `trackforge_core/ocr/letters.npz` (about 400 kB). The scripts here made that file; the program does not need them.

Nothing from films is used. The scripts make up lines the way subtitles look – words of 22 languages about as often as people say them, with
dialogue dashes, quotation marks, numbers, song signs –, draw them with free fonts in the sizes of DVDs and Blu-rays, spoil them the way
discs do (few shades, letters eaten by their outline, squeezed for 16:9) and cut them into lines with the same code that later cuts real
captions (`trackforge_core/ocr/lines.py`).

| File | What is in it |
|---|---|
| `text.py` | made-up lines, the alphabet |
| `draw.py` | drawing of lines, the choice of fonts |
| `model.py` | the network in JAX; `trackforge_core/ocr/net.py` computes the same with numpy |
| `train.py` | teaching, and packing into `letters.npz` |

## Teach it again

Linux, Python 3.12, `fontconfig`; about three hours on two processor cores, no graphics card.

```
pip install numpy pillow fonttools jax optax

# words: the lists "word count", one file for every language of text.LANGS, saved as cs.txt, sk.txt …
git clone --depth 1 https://github.com/hermitdave/FrequencyWords

# fonts: the free ones of Ubuntu; more families that know Czech letters help, they are listed in draw.FAMILIES
apt install fonts-liberation fonts-dejavu fonts-freefont-ttf fonts-texgyre fonts-lmodern fonts-open-sans fonts-noto-core fonts-crosextra-carlito \
            fonts-urw-base35 fonts-croscore fonts-tiresias fonts-paratype fonts-ubuntu fonts-lato fonts-cantarell fonts-adf-verana

python scripts/ocr/train.py --words WORDS --fonts FONTS --out letters_big.npz --steps 16000
python scripts/ocr/train.py --pack letters_big.npz trackforge_core/ocr/letters.npz
```

`--fonts` is a folder with fonts that are not installed; `--start older.npz` goes on with what is already known. Every 250 steps one line says
how many letters of new made-up lines were wrong.

A new file has to pass `tests/core/t47_ocr.py` (captions drawn by FFmpeg, which the scripts here have nothing in common with), and should be
tried on a few real discs: `python -m trackforge_core ocr FILM --srt FOLDER`.
