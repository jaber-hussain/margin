"""Devanagari -> Roman Urdu, for when the local AI is off. Whisper writes spoken Urdu in Hindi letters; this
turns "मुझे कल को रिमाइंड कर देना" into "mujhe kal ko rimaind kar dena" (rough, but readable and parseable)."""

from __future__ import annotations

import re

V = {"अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ऋ": "ri", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au",
     "ऍ": "e", "ऑ": "o"}
M = {"ा": "a", "ि": "i", "ी": "i", "ु": "u", "ू": "u", "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au", "ॅ": "e", "ॉ": "o"}
C = {"क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n", "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "n", "ट": "t", "ठ": "th",
     "ड": "d", "ढ": "dh", "ण": "n", "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n", "प": "p", "फ": "ph", "ब": "b", "भ": "bh",
     "म": "m", "य": "y", "र": "r", "ल": "l", "व": "w", "श": "sh", "ष": "sh", "स": "s", "ह": "h", "क़": "q", "ख़": "kh", "ग़": "gh",
     "ज़": "z", "फ़": "f", "ड़": "r", "ढ़": "rh"}
NUKTA = {"क": "q", "ख": "kh", "ग": "gh", "ज": "z", "फ": "f", "ड": "r", "ढ": "rh"}
DEVANAGARI = re.compile(r"[\u0900-\u097F]")


def has_devanagari(text: str) -> bool:
    return bool(DEVANAGARI.search(text or ""))


def _syllables(w: str) -> list[list[str]]:
    """[[consonant, vowel], ...]: vowel is a matra's sound, "a" (inherent), "" (virama) or a standalone vowel."""
    out, i = [], 0
    while i < len(w):
        ch = w[i]
        if ch in C:
            base = C[ch]
            if i + 1 < len(w) and w[i + 1] == "़":  # nukta
                base = NUKTA.get(ch, base)
                i += 1
            nxt = w[i + 1] if i + 1 < len(w) else ""
            if nxt in M:
                out.append([base, "aa" if nxt == "ा" else M[nxt]]); i += 2; continue
            if nxt == "्":
                out.append([base, ""]); i += 2; continue
            out.append([base, "a"]); i += 1; continue
        if ch in V:
            out.append(["", V[ch]])
        elif ch in ("ं", "ँ") and out:
            out[-1][1] += "n"
        elif ch == "ः" and out:
            out[-1][1] += "h"
        elif ch in ("।", "॥"):
            out.append(["", "."])
        else:
            out.append(["", ch])
        i += 1
    return out


def _word(w: str) -> str:
    syl = _syllables(w)
    n = len(syl)
    # The inherent "a" isn't said at the end of a word, nor between two sounded syllables (karana -> karna,
    # ahamad -> ahmad). Work from the end so the decision for each syllable sees its neighbour's final form.
    if n > 1 and syl[-1][0] and syl[-1][1] == "a":
        syl[-1][1] = ""
    k = n - 2
    while k >= 1:
        c, v = syl[k]
        if c and v == "a" and syl[k - 1][1] and syl[k + 1][0] and syl[k + 1][1]:
            syl[k][1] = ""
            k -= 2  # never two in a row
            continue
        k -= 1
    s = "".join(c + v for c, v in syl)
    return re.sub(r"aa$", "a", s)  # karnaa -> karna, as Roman Urdu is written


def to_roman(text: str) -> str:
    s = re.sub(r"[\u0900-\u097F]+", lambda m: _word(m.group(0)), text or "")
    s = re.sub(r"\s+", " ", s).strip()
    return s[:1].upper() + s[1:]
