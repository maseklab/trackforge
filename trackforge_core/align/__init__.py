"""A map of the whole film: where every piece of the good film is in the dub (0.36.0-dev.3).

The older measuring (measure.py) looks at places and asks how far the dub is from the model there. That is enough for two files with
the same cut. Another cut of the film has scenes missing or added, sometimes dozens of them, and steps of tens of milliseconds
where the reels were joined. So both tracks are listened to once from the beginning to the end and compared as a whole:

  ear.py       onsets of the energy in 24 bands – music, effects and laughter are in both languages, and in most bands they are not
               covered by the speech, which every language has its own; and when somebody speaks, because both languages do at once
  search.py    every window of the film is looked for in the whole dub, at several speeds when the speed is not known
  evidence.py  the parts of the film that explain the sound best
  fine.py      milliseconds along the parts and the exact places between them
  mapping.py   all of it together: find() → Map
  files.py     the tracks of two films, every file read once
  cuts.py      the picture where exactly a scene was cut, what the dub shows instead of it, and short scenes the sound missed
  sight.py, seen.py   (0.36.0-dev.8) the map by the picture alone, for two films whose sound has nothing in common
  along.py     … and where the sound of the dub is along such a map

Nothing here decides whether the result is good enough; the map says how clear everything is.
"""
from .ear import Ear, listen
from .mapping import FOUND, NOT_FOUND, Join, Map, Part, find

__all__ = ["Ear", "FOUND", "Join", "Map", "NOT_FOUND", "Part", "find", "listen"]
