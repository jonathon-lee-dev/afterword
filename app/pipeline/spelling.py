"""Australian spelling for what the speech engines write (they learned mostly American English).

A fixed list of word forms: "organization" becomes "organisation", "color" "colour", "focussed" "focused".
Only words with one Australian spelling whatever they mean are on it, so "meter", "program", "license",
"practice" and "check" are left alone, and so is "labor" (the Labor Party).

A word keeps its time span, punctuation and confidence: it is the same word, spelled the house way, so a
word the engine was unsure of stays marked unsure. A capitalised word inside a sentence is left alone: it
is likely part of a name ("World Health Organization").

It runs before the vocabulary list (vocabulary.py), so the list has the last word: a rule there sees the
Australian spelling ("organisation"), and can put any spelling back.
"""

import re

from .types import Turn

# Punctuation before a word, the word, then a possessive ending and punctuation after it (as vocabulary.py).
_PARTS = re.compile(r"^(\W*)(.*?)((?:['’]s)?\W*)$", re.DOTALL)
_SENTENCE_END = (".", "?", "!")

# Verbs spelled -ize in American English and -ise in Australian, given by their stem ("organ" + "ize").
# Words that keep their z everywhere ("size", "prize", "seize", "capsize") are simply not listed.
_IZE_STEMS = """
    apolog author capital categor central character civil critic custom digit emphas energ familiar final
    formal general glob harmon hospital initial item jeopard legal local maxim memor minim mobil modern
    monet normal optim organ personal popular priorit public random real recogn revolution sanit scrutin
    special stabil standard subsid summar symbol sympath synchron util visual
""".split()
_IZE_ENDINGS = (("ize", "ise"), ("izes", "ises"), ("ized", "ised"), ("izing", "ising"), ("ization", "isation"),
                ("izations", "isations"), ("izer", "iser"), ("izers", "isers"))

# American -yze verbs: analyse, paralyse, catalyse.
_YZE_STEMS = ("anal", "paral", "catal")
_YZE_ENDINGS = (("yze", "yse"), ("yzes", "yses"), ("yzed", "ysed"), ("yzing", "ysing"), ("yzer", "yser"), ("yzers", "ysers"))

# American -or nouns that are -our here, with the forms built on them.
_OUR = """
    color colors colored coloring colorful
    favor favors favored favoring favorable favorite favorites
    honor honors honored honoring honorable
    neighbor neighbors neighboring neighborhood neighborhoods
    behavior behaviors behavioral
    flavor flavors flavored
    humor
    rumor rumors
    harbor harbors
    vapor vapors
    endeavor endeavors endeavored endeavoring
    odor odors
    rigor
    armor
    parlor
""".split()

_OTHER = {
    # -er here -re
    "center": "centre", "centers": "centres", "centered": "centred", "centering": "centring",
    "theater": "theatre", "theaters": "theatres", "liter": "litre", "liters": "litres",
    "fiber": "fibre", "fibers": "fibres", "somber": "sombre", "meager": "meagre",
    # -ense here
    "defense": "defence", "offense": "offence", "pretense": "pretence",
    # a doubled l before -ed, -ing, -er
    "traveled": "travelled", "traveling": "travelling", "traveler": "traveller", "travelers": "travellers",
    "canceled": "cancelled", "canceling": "cancelling",
    "labeled": "labelled", "labeling": "labelling",
    "modeled": "modelled", "modeling": "modelling",
    "signaled": "signalled", "signaling": "signalling",
    "fueled": "fuelled", "fueling": "fuelling",
    "leveled": "levelled", "leveling": "levelling",
    "totaled": "totalled", "totaling": "totalling",
    "counseling": "counselling", "counselor": "counsellor", "counselors": "counsellors",
    "jeweler": "jeweller", "jewelry": "jewellery",
    # a single l
    "enroll": "enrol", "enrolls": "enrols", "enrollment": "enrolment", "enrollments": "enrolments",
    "fulfill": "fulfil", "fulfills": "fulfils", "fulfillment": "fulfilment",
    "installment": "instalment", "installments": "instalments",
    "skillful": "skilful", "willful": "wilful", "instill": "instil",
    # one s in focus's forms
    "focussed": "focused", "focussing": "focusing", "focusses": "focuses", "refocussed": "refocused",
    # others
    "catalog": "catalogue", "catalogs": "catalogues", "analog": "analogue",
    "gray": "grey", "aluminum": "aluminium", "mold": "mould", "molds": "moulds", "moldy": "mouldy",
    "plow": "plough", "cozy": "cosy", "pajamas": "pyjamas", "skeptical": "sceptical", "skeptic": "sceptic",
    "maneuver": "manoeuvre", "maneuvers": "manoeuvres", "aging": "ageing",
    "acknowledgment": "acknowledgement", "acknowledgments": "acknowledgements",
    "practicing": "practising", "practiced": "practised",
    "pediatric": "paediatric", "pediatrician": "paediatrician", "orthopedic": "orthopaedic",
    "anesthetic": "anaesthetic", "anesthesia": "anaesthesia",
}


def _spellings() -> dict[str, str]:
    found = dict(_OTHER)
    for stem in _IZE_STEMS:
        for american, australian in _IZE_ENDINGS:
            found[stem + american] = stem + australian
    for stem in _YZE_STEMS:
        for american, australian in _YZE_ENDINGS:
            found[stem + american] = stem + australian
    for word in _OUR:
        found.setdefault(word, word.replace("or", "our", 1))
    return found


SPELLINGS = _spellings()


def australian(turns: list[Turn]) -> int:
    """Respell American words the Australian way, in place. Returns how many words changed."""
    count = 0
    for turn in turns:
        sentence_start = True
        for word in turn.words:
            lead, core, tail = _PARTS.match(word.text).groups()
            right = SPELLINGS.get(core.lower())
            capitalised = core[:1].isupper()
            if right and (sentence_start or not capitalised):
                if core.isupper() and len(core) > 1:
                    right = right.upper()
                elif capitalised:
                    right = right[0].upper() + right[1:]
                word.text = lead + right + tail
                count += 1
            sentence_start = word.text.rstrip("\"'’”)").endswith(_SENTENCE_END)
    return count
