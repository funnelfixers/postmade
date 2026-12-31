"""Free fonts that ship with the app for the text in reels and carousels (OFL or Apache 2.0, licences in fonts/library/licenses).

scale: handwriting is drawn small inside its em box. The font is set that much larger, so a text keeps about the same
visible size when you switch fonts (Raoul's sizes are chosen for a normal serif/sans)."""
import os

DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'fonts', 'library')
LIBRARY = {   # id (= file name): (name, group, scale)
    'inter-regular': ('Inter', 'sans', 1),   # the chat bubbles (chatreel.py): closest free font to the one on an iPhone
    'dm-sans-medium': ('DM Sans', 'sans', 1), 'dm-sans-bold': ('DM Sans Bold', 'sans', 1),
    'instrument-sans-semibold': ('Instrument Sans', 'sans', 1), 'poppins-semibold': ('Poppins', 'sans', 0.95),
    'montserrat-bold': ('Montserrat', 'sans', 0.95), 'space-grotesk-bold': ('Space Grotesk', 'sans', 1),
    'archivo-black': ('Archivo Black', 'sans', 0.95), 'anton': ('Anton', 'sans', 1), 'bebas-neue': ('Bebas Neue', 'sans', 1.15),
    'oswald-semibold': ('Oswald', 'sans', 0.95), 'barlow-condensed-semibold': ('Barlow Condensed', 'sans', 1.1),
    'caveat-semibold': ('Caveat', 'hand', 1.3), 'caveat-brush': ('Caveat Brush', 'hand', 1.2),
    'covered-by-your-grace': ('Covered By Your Grace', 'hand', 1.15), 'reenie-beanie': ('Reenie Beanie', 'hand', 1.4),
    'nothing-you-could-do': ('Nothing You Could Do', 'hand', 1.05), 'shadows-into-light': ('Shadows Into Light', 'hand', 1.15),
    'la-belle-aurore': ('La Belle Aurore', 'hand', 1.25), 'homemade-apple': ('Homemade Apple', 'hand', 0.9),
    'patrick-hand': ('Patrick Hand', 'hand', 1.15), 'mansalva': ('Mansalva', 'hand', 1.15),
    'permanent-marker': ('Permanent Marker', 'hand', 0.95), 'rock-salt': ('Rock Salt', 'hand', 0.75),
}

def path(key): return os.path.join(DIR, key + '.ttf')

def scale(file):
    """How much larger a font file is set than the asked size (1 for uploads and the built-in fonts)."""
    d, name = os.path.split(file)
    return LIBRARY[name[:-4]][2] if d == DIR and name[:-4] in LIBRARY else 1
