#!/usr/bin/env python3
"""Test the pattern that looks for a cited article number in the words of the citing article.

  python3 -I tools/test_mention.py

`mention_re` (tools/generate.py) is a pattern finder, not a proof. These cases pin down what it
is meant to find and to leave alone; add one whenever a miss or a false hit is reported.
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from generate import SPACES, mention_re

CASES = [
    # number as LEGI writes it, words of the citing article, should it be found?
    ("L122-14-4", "prévues aux articles L. 122-14-4, L. 122-9 et L.122-32-6 du code du travail", True),
    ("L122-9", "prévues aux articles L. 122-14-4, L. 122-9 et L.122-32-6 du code du travail", True),
    ("L122-32", "prévues aux articles L. 122-14-4, L. 122-9 et L.122-32-6 du code du travail", False),
    ("L122-1", "prévues aux articles L. 122-14-4, L. 122-9 et L.122-32-6", False),
    ("L122-4", "l'article L. 122-4 A du code", False),
    ("L6332-7", "aux 1° à 5° de l'article L.\u00a06332-7 du code du travail", True),
    ("R131-25", "L'article R. 131-25 est rédigé comme suit", True),
    ("R*111-1-1", "défini à l'article R.* 111-1-1 du code", True),
    ("R*111-1-1", "défini à l'article R. 111-1-1 du code", True),
    ("R111-1", "l'article R. * 111-1 du code", True),
    ("LO111-4", "l'article L.O. 111-4 du code électoral", True),
    ("D6332-20", "l'article D. 6332-20", True),
    ("A231-1", "l'article A. 231-1", True),
    # a number without a letter in front only counts after "article(s)" or "art."
    ("2", "les conditions fixées à l'article 2 de la loi n° 88-1028 du 9 novembre 1988", True),
    ("2", "dans un délai de 2 mois à compter", False),
    ("8", "créée par l'article 8 de la loi du 7 août 1974", True),
    ("1", "en application de l'article 1er de la loi", True),
    ("1", "l'article 1er bis de la loi", False),
    ("5", "aux articles 2, 3 et 5 de la présente loi", True),
    ("5", "aux articles 3, 5 et 7. Le ministre", True),
    ("158", "conformément à l'article 148. Le maire 158 fois", False),
    ("1316-1", "aux articles 1316-1 et 1316-4", True),
    ("1316-4", "aux articles 1316-1 et 1316-4", True),
    # Latin suffixes and letters make another article
    ("182", "du I de l'article 182 B applicable aux sommes", False),
    ("182 B", "du I de l'article 182 B applicable aux sommes", True),
    ("199", "à l'article 199 undecies B du code", False),
    ("199 undecies", "à l'article 199 undecies B du code", False),
    ("199 undecies B", "prévue à l'article 199 undecies B du code général des impôts", True),
    ("39", "les articles 39 A, 39 B et 39 du code", True),
    ("39", "les articles 39 A et 39 B du code", False),
    ("4", "l'article 4 bis", False),
    ("4 bis", "l'article 4 bis de la loi", True),
    ("12", "L'article 12 Ter", False),
    ("Annexe I", "figurant à l'annexe I du présent arrêté", True),
]

bad = [(n, t, w) for n, t, w in CASES if bool(mention_re(n).search(t.translate(SPACES))) != w]
for n, t, w in bad:
    print(f"wrong: {n!r} should {'be found' if w else 'not be found'} in {t!r}")
if bad:
    sys.exit(1)
print(f"ok: {len(CASES)} cases")
