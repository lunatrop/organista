"""Offline Org-mode LaTeX fragment parser and LaTeX-to-MathML Core compiler."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from typing import Callable

from organista.org_parser import OrgDocument

_MATHML_NS = "http://www.w3.org/1998/Math/MathML"

# --- Org options ---

_TEX_OPTION_RE = re.compile(r"^tex:(\S+)$", re.IGNORECASE)


def resolve_latex_mode(doc: OrgDocument) -> str:
    """Resolve Org #+OPTIONS tex:... setting to 'mathml', 'verbatim', or 'off'."""
    options = doc.metadata.get("OPTIONS", "")
    for token in options.split():
        match = _TEX_OPTION_RE.match(token)
        if not match:
            continue
        val = match.group(1).lower()
        if val in ("nil", "false", "0", "no"):
            return "off"
        if val == "verbatim":
            return "verbatim"
        return "mathml"
    return "mathml"


# --- Symbol, operator, function, and entity tables ---

_IDENT_SYMBOLS: dict[str, str] = {
    # Lowercase Greek
    "alpha": "α",
    "beta": "β",
    "gamma": "γ",
    "delta": "δ",
    "epsilon": "ϵ",
    "varepsilon": "ε",
    "zeta": "ζ",
    "eta": "η",
    "theta": "θ",
    "vartheta": "ϑ",
    "iota": "ι",
    "kappa": "κ",
    "varkappa": "ϰ",
    "lambda": "λ",
    "mu": "μ",
    "nu": "ν",
    "xi": "ξ",
    "omicron": "ο",
    "pi": "π",
    "varpi": "ϖ",
    "rho": "ρ",
    "varrho": "ϱ",
    "sigma": "σ",
    "varsigma": "ς",
    "tau": "τ",
    "upsilon": "υ",
    "phi": "ϕ",
    "varphi": "φ",
    "chi": "χ",
    "psi": "ψ",
    "omega": "ω",
    "digamma": "ϝ",
    # Uppercase Greek
    "Gamma": "Γ",
    "Delta": "Δ",
    "Theta": "Θ",
    "Lambda": "Λ",
    "Xi": "Ξ",
    "Pi": "Π",
    "Sigma": "Σ",
    "Upsilon": "Υ",
    "Phi": "Φ",
    "Psi": "Ψ",
    "Omega": "Ω",
    # Letterlike & miscellaneous math identifiers
    "ell": "ℓ",
    "hbar": "ℏ",
    "hslash": "ℏ",
    "imath": "ı",
    "jmath": "ȷ",
    "wp": "℘",
    "Re": "ℜ",
    "Im": "ℑ",
    "aleph": "ℵ",
    "beth": "ℶ",
    "gimel": "ℷ",
    "daleth": "ℸ",
    "partial": "∂",
    "nabla": "∇",
    "infty": "∞",
    "emptyset": "∅",
    "varnothing": "∅",
    "angle": "∠",
    "measuredangle": "∡",
    "triangle": "△",
    "Box": "□",
    "square": "□",
    "forall": "∀",
    "exists": "∃",
    "nexists": "∄",
    "neg": "¬",
    "lnot": "¬",
    "top": "⊤",
    "bot": "⊥",
    "therefore": "∴",
    "because": "∵",
}

_OP_SYMBOLS: dict[str, str] = {
    # Binary & arithmetic
    "pm": "±",
    "mp": "∓",
    "times": "×",
    "div": "÷",
    "cdot": "⋅",
    "ast": "∗",
    "star": "⋆",
    "circ": "∘",
    "bullet": "∙",
    "oplus": "⊕",
    "ominus": "⊖",
    "otimes": "⊗",
    "oslash": "⊘",
    "odot": "⊙",
    "dagger": "†",
    "ddagger": "‡",
    "amalg": "⨿",
    "setminus": "∖",
    "backslash": "\\",
    "cup": "∪",
    "cap": "∩",
    "sqcup": "⊔",
    "sqcap": "⊓",
    "vee": "∨",
    "lor": "∨",
    "wedge": "∧",
    "land": "∧",
    "wr": "≀",
    "diamond": "⋄",
    "uplus": "⊎",
    # Relations
    "le": "≤",
    "leq": "≤",
    "ge": "≥",
    "geq": "≥",
    "neq": "≠",
    "ne": "≠",
    "approx": "≈",
    "equiv": "≡",
    "cong": "≅",
    "sim": "∼",
    "simeq": "≃",
    "asymp": "≍",
    "propto": "∝",
    "prec": "≺",
    "succ": "≻",
    "preceq": "≼",
    "succeq": "≽",
    "ll": "≪",
    "gg": "≫",
    "in": "∈",
    "notin": "∉",
    "ni": "∋",
    "owns": "∋",
    "subset": "⊂",
    "supset": "⊃",
    "subseteq": "⊆",
    "supseteq": "⊇",
    "subsetneq": "⊊",
    "supsetneq": "⊋",
    "sqsubseteq": "⊑",
    "sqsupseteq": "⊒",
    "vdash": "⊢",
    "dashv": "⊣",
    "models": "⊨",
    "perp": "⊥",
    "parallel": "∥",
    "mid": "∣",
    "nmid": "∤",
    "colon": ":",
    "doteq": "≐",
    "triangleq": "≜",
    # Arrows
    "to": "→",
    "rightarrow": "→",
    "leftarrow": "←",
    "gets": "←",
    "leftrightarrow": "↔",
    "Rightarrow": "⇒",
    "implies": "⇒",
    "Leftarrow": "⇐",
    "impliedby": "⇐",
    "Leftrightarrow": "⇔",
    "iff": "⇔",
    "mapsto": "↦",
    "longmapsto": "⟼",
    "longrightarrow": "⟶",
    "longleftarrow": "⟵",
    "longleftrightarrow": "⟷",
    "Longrightarrow": "⟹",
    "Longleftarrow": "⟸",
    "Longleftrightarrow": "⟺",
    "uparrow": "↑",
    "downarrow": "↓",
    "updownarrow": "↕",
    "Uparrow": "⇑",
    "Downarrow": "⇓",
    "Updownarrow": "⇕",
    "nearrow": "↗",
    "searrow": "↘",
    "swarrow": "↙",
    "nwarrow": "↖",
    "hookrightarrow": "↪",
    "hookleftarrow": "↩",
    "rightharpoonup": "⇀",
    "rightharpoondown": "⇁",
    "leftharpoonup": "↼",
    "leftharpoondown": "↽",
    # Delimiters & dots
    "{": "{",
    "}": "}",
    "|": "‖",
    "Vert": "‖",
    "lVert": "‖",
    "rVert": "‖",
    "vert": "|",
    "lvert": "|",
    "rvert": "|",
    "langle": "⟨",
    "rangle": "⟩",
    "lfloor": "⌊",
    "rfloor": "⌋",
    "lceil": "⌈",
    "rceil": "⌉",
    "dots": "…",
    "ldots": "…",
    "cdots": "⋯",
    "vdots": "⋮",
    "ddots": "⋱",
    "prime": "′",
    "$": "$",
    "%": "%",
    "&": "&",
    "#": "#",
    "_": "_",
}

_UNDEROVER_BIGOPS: dict[str, str] = {
    "sum": "∑",
    "prod": "∏",
    "coprod": "∐",
    "bigcup": "⋃",
    "bigcap": "⋂",
    "bigoplus": "⨁",
    "bigotimes": "⨂",
    "bigodot": "⨀",
    "bigsqcup": "⨆",
    "bigvee": "⋁",
    "bigwedge": "⋀",
    "biguplus": "⊎",
}

_INTEGRAL_OPS: dict[str, str] = {
    "int": "∫",
    "iint": "∬",
    "iiint": "∭",
    "oint": "∮",
    "oiint": "∯",
}

_LIMIT_FUNCS: dict[str, str] = {
    "lim": "lim",
    "limsup": "lim sup",
    "liminf": "lim inf",
    "sup": "sup",
    "inf": "inf",
    "max": "max",
    "min": "min",
    "det": "det",
    "gcd": "gcd",
    "Pr": "Pr",
    "argmax": "arg max",
    "argmin": "arg min",
}

_PLAIN_FUNCS: frozenset[str] = frozenset(
    {
        "sin",
        "cos",
        "tan",
        "cot",
        "sec",
        "csc",
        "arcsin",
        "arccos",
        "arctan",
        "sinh",
        "cosh",
        "tanh",
        "coth",
        "log",
        "ln",
        "lg",
        "exp",
        "deg",
        "dim",
        "ker",
        "hom",
        "arg",
        "lcm",
        "erf",
        "diag",
        "tr",
        "rank",
        "span",
        "Var",
        "Cov",
        "mod",
    }
)

_ACCENTS: dict[str, tuple[str, str]] = {
    # command: (position 'over'|'under', unicode glyph)
    "hat": ("over", "^"),
    "widehat": ("over", "^"),
    "bar": ("over", "¯"),
    "overline": ("over", "¯"),
    "underline": ("under", "_"),
    "vec": ("over", "→"),
    "overrightarrow": ("over", "→"),
    "overleftarrow": ("over", "←"),
    "tilde": ("over", "~"),
    "widetilde": ("over", "~"),
    "dot": ("over", "˙"),
    "ddot": ("over", "¨"),
    "dddot": ("over", "⃛"),
    "check": ("over", "ˇ"),
    "breve": ("over", "˘"),
    "acute": ("over", "´"),
    "grave": ("over", "`"),
    "mathring": ("over", "˚"),
    "overbrace": ("over", "⏞"),
    "underbrace": ("under", "⏟"),
}

_SPACING_CMDS: dict[str, str] = {
    "quad": "1em",
    "qquad": "2em",
    ",": "0.167em",
    ":": "0.222em",
    ";": "0.278em",
    " ": "0.25em",
    "!": "-0.167em",
    "enspace": "0.5em",
    "thinspace": "0.167em",
    "thickspace": "0.278em",
}

_DELIM_SIZE_CMDS: dict[str, str] = {
    "big": "1.2em",
    "bigl": "1.2em",
    "bigr": "1.2em",
    "bigm": "1.2em",
    "Big": "1.6em",
    "Bigl": "1.6em",
    "Bigr": "1.6em",
    "Bigm": "1.6em",
    "bigg": "2.0em",
    "biggl": "2.0em",
    "biggr": "2.0em",
    "biggm": "2.0em",
    "Bigg": "2.5em",
    "Biggl": "2.5em",
    "Biggr": "2.5em",
    "Biggm": "2.5em",
}

_STYLE_SWITCH_CMDS: frozenset[str] = frozenset(
    {"displaystyle", "textstyle", "scriptstyle", "scriptscriptstyle", "limits", "nolimits"}
)

_TEXT_CMDS: dict[str, str] = {
    "text": "",
    "textrm": "",
    "textup": "",
    "textnormal": "",
    "mbox": "",
    "hbox": "",
    "textbf": "org-mtext-bold",
    "textit": "org-mtext-italic",
    "emph": "org-mtext-italic",
    "texttt": "org-mtext-mono",
}

_FONT_CMDS: dict[str, str] = {
    "mathbb": "bb",
    "mathcal": "cal",
    "mathscr": "cal",
    "mathfrak": "frak",
    "mathbf": "bf",
    "bm": "bf",
    "boldsymbol": "bf",
    "mathsf": "sf",
    "mathtt": "tt",
    "mathrm": "rm",
    "mathit": "it",
    "operatorname": "rm",
}

_MATRIX_ENVS: dict[str, tuple[str, str]] = {
    "matrix": ("", ""),
    "smallmatrix": ("", ""),
    "pmatrix": ("(", ")"),
    "bmatrix": ("[", "]"),
    "Bmatrix": ("{", "}"),
    "vmatrix": ("|", "|"),
    "Vmatrix": ("‖", "‖"),
}

_ALIGN_ENVS: frozenset[str] = frozenset(
    {"align", "align*", "aligned", "flalign", "flalign*", "split", "eqnarray", "eqnarray*"}
)
_GATHER_ENVS: frozenset[str] = frozenset(
    {"gather", "gather*", "gathered", "multline", "multline*"}
)
_NUMBERED_ENVS: frozenset[str] = frozenset(
    {"equation", "align", "gather", "multline", "eqnarray", "flalign"}
)
_CASES_ENVS: frozenset[str] = frozenset({"cases", "dcases"})

IS_MATH_ENV: frozenset[str] = (
    frozenset(_MATRIX_ENVS)
    | _ALIGN_ENVS
    | _GATHER_ENVS
    | _NUMBERED_ENVS
    | _CASES_ENVS
    | frozenset({"equation*", "displaymath", "math", "array", "subequations"})
)

_PROSE_EXTRA_ENTITIES: dict[str, str] = {
    # Currencies & trademarks
    "dollar": "$",
    "USD": "$",
    "cent": "¢",
    "pound": "£",
    "yen": "¥",
    "euro": "€",
    "EUR": "€",
    "GBP": "£",
    "JPY": "¥",
    "curren": "¤",
    "bitcoin": "₿",
    "copy": "©",
    "textcopyright": "©",
    "reg": "®",
    "textregistered": "®",
    "trade": "™",
    "texttrademark": "™",
    "LaTeX": "LaTeX",
    "TeX": "TeX",
    # Spaces, dashes, quotes, punctuation
    "nbsp": "\u00a0",
    "thinsp": "\u2009",
    "ensp": "\u2002",
    "emsp": "\u2003",
    "shy": "\u00ad",
    "zwnj": "\u200c",
    "zwj": "\u200d",
    "lrm": "\u200e",
    "rlm": "\u200f",
    "mdash": "—",
    "ndash": "–",
    "hellip": "…",
    "lsquo": "‘",
    "rsquo": "’",
    "ldquo": "“",
    "rdquo": "”",
    "laquo": "«",
    "raquo": "»",
    "lsaquo": "‹",
    "rsaquo": "›",
    "sbquo": "‚",
    "bdquo": "„",
    "iquest": "¿",
    "iexcl": "¡",
    "ordf": "ª",
    "ordm": "º",
    "brvbar": "¦",
    "uml": "¨",
    "macr": "¯",
    "acute": "´",
    "cedil": "¸",
    "asciitilde": "~",
    "asciicircum": "^",
    "slash": "/",
    "textbackslash": "\\",
    "textbar": "|",
    "textless": "<",
    "textgreater": ">",
    "sect": "§",
    "S": "§",
    "para": "¶",
    "P": "¶",
    "dag": "†",
    "ddag": "‡",
    # Arrows (HTML / Org shorthands)
    "rarr": "→",
    "larr": "←",
    "harr": "↔",
    "uarr": "↑",
    "darr": "↓",
    "rArr": "⇒",
    "Rarr": "⇒",
    "lArr": "⇐",
    "Larr": "⇐",
    "hArr": "⇔",
    "Harr": "⇔",
    "uArr": "⇑",
    "Uarr": "⇑",
    "dArr": "⇓",
    "Darr": "⇓",
    "crarr": "↵",
    # Bullets, symbols, suits, dingbats
    "bull": "•",
    "middot": "·",
    "sdot": "⋅",
    "checkmark": "✓",
    "tick": "✓",
    "cross": "✗",
    "loz": "◊",
    "lozenge": "◊",
    "Diamond": "◇",
    "spades": "♠",
    "spadesuit": "♠",
    "clubs": "♣",
    "clubsuit": "♣",
    "hearts": "♥",
    "heartsuit": "♥",
    "diams": "♦",
    "diamondsuit": "♦",
    "smiley": "☺",
    "blacksmiley": "☻",
    "sad": "☹",
    "frowny": "☹",
    "maltese": "✠",
    "phone": "☎",
    "skull": "☠",
    "biohazard": "☣",
    "radioactive": "☢",
    "female": "♀",
    "male": "♂",
    "venus": "♀",
    "mars": "♂",
    "sun": "☀",
    "moon": "☽",
    "earth": "♁",
    "anchor": "⚓",
    "warning": "⚠",
    "coffee": "☕",
    "bigstar": "★",
    # Units, fractions, superscripts
    "deg": "°",
    "degree": "°",
    "celsius": "℃",
    "fahrenheit": "℉",
    "angstrom": "Å",
    "micro": "µ",
    "ohm": "Ω",
    "mho": "℧",
    "permil": "‰",
    "pertenk": "‱",
    "arcmin": "′",
    "arcsec": "″",
    "Prime": "″",
    "frac12": "½",
    "onehalf": "½",
    "frac14": "¼",
    "onequarter": "¼",
    "frac34": "¾",
    "threequarters": "¾",
    "frac13": "⅓",
    "frac23": "⅔",
    "frac15": "⅕",
    "frac18": "⅛",
    "frac38": "⅜",
    "frac58": "⅝",
    "frac78": "⅞",
    "sup1": "¹",
    "sup2": "²",
    "sup3": "³",
    # HTML / Org math aliases
    "plusmn": "±",
    "divide": "÷",
    "not": "¬",
    "there4": "∴",
    "becaus": "∵",
    "exist": "∃",
    "empty": "∅",
    "isin": "∈",
    "sub": "⊂",
    "sup": "⊃",
    "nsub": "⊄",
    "sube": "⊆",
    "supe": "⊇",
    "and": "∧",
    "or": "∨",
    "infin": "∞",
    "ang": "∠",
    "radic": "√",
    "surd": "√",
    "prop": "∝",
    "part": "∂",
    "alefsym": "ℵ",
    "weierp": "℘",
    "image": "ℑ",
    "real": "ℜ",
    "thetasym": "ϑ",
    "upsih": "ϒ",
    "piv": "ϖ",
    # Accented Latin & European letters
    "Agrave": "À",
    "agrave": "à",
    "Aacute": "Á",
    "aacute": "á",
    "Acirc": "Â",
    "acirc": "â",
    "Atilde": "Ã",
    "atilde": "ã",
    "Auml": "Ä",
    "auml": "ä",
    "Aring": "Å",
    "aring": "å",
    "AA": "Å",
    "aa": "å",
    "AElig": "Æ",
    "aelig": "æ",
    "AE": "Æ",
    "ae": "æ",
    "Ccedil": "Ç",
    "ccedil": "ç",
    "Egrave": "È",
    "egrave": "è",
    "Eacute": "É",
    "eacute": "é",
    "Ecirc": "Ê",
    "ecirc": "ê",
    "Euml": "Ë",
    "euml": "ë",
    "Igrave": "Ì",
    "igrave": "ì",
    "Iacute": "Í",
    "iacute": "í",
    "Icirc": "Î",
    "icirc": "î",
    "Iuml": "Ï",
    "iuml": "ï",
    "ETH": "Ð",
    "eth": "ð",
    "Ntilde": "Ñ",
    "ntilde": "ñ",
    "Ograve": "Ò",
    "ograve": "ò",
    "Oacute": "Ó",
    "oacute": "ó",
    "Ocirc": "Ô",
    "ocirc": "ô",
    "Otilde": "Õ",
    "otilde": "õ",
    "Ouml": "Ö",
    "ouml": "ö",
    "Oslash": "Ø",
    "oslash": "ø",
    "O": "Ø",
    "o": "ø",
    "OElig": "Œ",
    "oelig": "œ",
    "OE": "Œ",
    "oe": "œ",
    "Ugrave": "Ù",
    "ugrave": "ù",
    "Uacute": "Ú",
    "uacute": "ú",
    "Ucirc": "Û",
    "ucirc": "û",
    "Uuml": "Ü",
    "uuml": "ü",
    "Yacute": "Ý",
    "yacute": "ý",
    "THORN": "Þ",
    "thorn": "þ",
    "szlig": "ß",
    "ss": "ß",
    "yuml": "ÿ",
    "Yuml": "Ÿ",
    "Scaron": "Š",
    "scaron": "š",
    "L": "Ł",
    "l": "ł",
    "i": "ı",
    "j": "ȷ",
    "fnof": "ƒ",
}

_ORG_ENTITIES: dict[str, str] = {}
_ORG_ENTITIES.update({k: v for k, v in _IDENT_SYMBOLS.items()})
_ORG_ENTITIES.update(
    {k: v for k, v in _OP_SYMBOLS.items() if k.isalpha() and len(k) > 1}
)
_ORG_ENTITIES.update(_UNDEROVER_BIGOPS)
_ORG_ENTITIES.update(_INTEGRAL_OPS)
_ORG_ENTITIES.update(_PROSE_EXTRA_ENTITIES)

# --- Unicode Mathematical Alphanumeric font mapping ---

_BB_EXC = {"C": "ℂ", "H": "ℍ", "N": "ℕ", "P": "ℙ", "Q": "ℚ", "R": "ℝ", "Z": "ℤ"}
_CAL_EXC = {
    "B": "ℬ",
    "E": "ℰ",
    "F": "ℱ",
    "H": "ℋ",
    "I": "ℐ",
    "L": "ℒ",
    "M": "ℳ",
    "R": "ℛ",
    "e": "ℯ",
    "g": "ℊ",
    "o": "ℴ",
}
_FRAK_EXC = {"C": "ℭ", "H": "ℌ", "I": "ℑ", "R": "ℜ", "Z": "ℨ"}


def _apply_math_font(text: str, style: str) -> str:
    """Map ASCII letters and digits to Unicode Mathematical Alphanumeric symbols."""
    if style in ("rm", "it"):
        return text
    out: list[str] = []
    for ch in text:
        code = ord(ch)
        if style == "bb":
            if ch in _BB_EXC:
                out.append(_BB_EXC[ch])
            elif "A" <= ch <= "Z":
                out.append(chr(0x1D538 + (code - ord("A"))))
            elif "a" <= ch <= "z":
                out.append(chr(0x1D552 + (code - ord("a"))))
            elif "0" <= ch <= "9":
                out.append(chr(0x1D7D8 + (code - ord("0"))))
            else:
                out.append(ch)
        elif style == "bf":
            if "A" <= ch <= "Z":
                out.append(chr(0x1D400 + (code - ord("A"))))
            elif "a" <= ch <= "z":
                out.append(chr(0x1D41A + (code - ord("a"))))
            elif "0" <= ch <= "9":
                out.append(chr(0x1D7CE + (code - ord("0"))))
            else:
                out.append(ch)
        elif style == "cal":
            if ch in _CAL_EXC:
                out.append(_CAL_EXC[ch])
            elif "A" <= ch <= "Z":
                out.append(chr(0x1D49C + (code - ord("A"))))
            elif "a" <= ch <= "z":
                out.append(chr(0x1D4B6 + (code - ord("a"))))
            else:
                out.append(ch)
        elif style == "frak":
            if ch in _FRAK_EXC:
                out.append(_FRAK_EXC[ch])
            elif "A" <= ch <= "Z":
                out.append(chr(0x1D504 + (code - ord("A"))))
            elif "a" <= ch <= "z":
                out.append(chr(0x1D51E + (code - ord("a"))))
            else:
                out.append(ch)
        elif style == "sf":
            if "A" <= ch <= "Z":
                out.append(chr(0x1D5A0 + (code - ord("A"))))
            elif "a" <= ch <= "z":
                out.append(chr(0x1D5BA + (code - ord("a"))))
            elif "0" <= ch <= "9":
                out.append(chr(0x1D7E2 + (code - ord("0"))))
            else:
                out.append(ch)
        elif style == "tt":
            if "A" <= ch <= "Z":
                out.append(chr(0x1D670 + (code - ord("A"))))
            elif "a" <= ch <= "z":
                out.append(chr(0x1D68A + (code - ord("a"))))
            elif "0" <= ch <= "9":
                out.append(chr(0x1D7F6 + (code - ord("0"))))
            else:
                out.append(ch)
        else:
            out.append(ch)
    return "".join(out)


# --- LaTeX pre-processing & tokenizer ---

_COMMENT_STRIP_RE = re.compile(r"(?<!\\)((?:\\\\)*)%.*$")
_LABEL_RE = re.compile(r"\\label\{[^{}]*\}")
_NONUM_RE = re.compile(r"\\(?:nonumber|notag)(?![A-Za-z])")
_TAG_RE = re.compile(r"\\tag(\*)?\s*\{((?:[^{}]|\{[^{}]*\})*)\}")
_TOKEN_RE = re.compile(r"\\[A-Za-z]+|\\.|[ \t\r\n]+|.")
_INFIX_CMDS = frozenset({r"\over", r"\atop", r"\choose"})
_ROW_BREAK_OPT_RE = re.compile(r"^\[[^\[\]]*\]")
_NESTED_INLINE_MATH_RE = re.compile(
    r"\\\((.+?)\\\)|(?<![\\$])\$(?!\s|\$)([^\$\n]+?)(?<![\s\\])\$",
    re.DOTALL,
)
_OUTER_ENV_RE = re.compile(r"^\s*\\begin\{([A-Za-z]+\*?)\}([\s\S]*?)\\end\{\1\}\s*$")


def _strip_comments(tex: str) -> str:
    return "\n".join(_COMMENT_STRIP_RE.sub(r"\1", line) for line in tex.splitlines())


def _esc(text: str) -> str:
    return html.escape(text, quote=False)


def _mtext_node(text: str, css_class: str = "") -> str:
    if not text:
        return ""
    # Preserve leading/trailing spaces inside MathML <mtext>.
    preserved = text
    if preserved.startswith(" "):
        preserved = "\u00a0" + preserved[1:]
    if preserved.endswith(" "):
        preserved = preserved[:-1] + "\u00a0"
    cls_attr = f' class="{css_class}"' if css_class else ""
    return f"<mtext{cls_attr}>{_esc(preserved)}</mtext>"


def _tokenize_tex(tex: str) -> list[str]:
    return _TOKEN_RE.findall(tex)


class _MathParser:
    """Fault-tolerant recursive-descent LaTeX math to MathML Core compiler."""

    def __init__(self, tokens: list[str], display: bool = False) -> None:
        self.tokens = tokens
        self.pos = 0
        self.display = display
        self.plain_parts: list[str] = []

    def _note(self, text: str) -> None:
        if text:
            self.plain_parts.append(text)

    def _skip_ws(self) -> None:
        while self.pos < len(self.tokens) and self.tokens[self.pos].isspace():
            self.pos += 1

    def _peek(self, skip_ws: bool = True) -> str | None:
        idx = self.pos
        if skip_ws:
            while idx < len(self.tokens) and self.tokens[idx].isspace():
                idx += 1
        if idx >= len(self.tokens):
            return None
        return self.tokens[idx]

    def _consume(self, skip_ws: bool = True) -> str | None:
        if skip_ws:
            self._skip_ws()
        if self.pos >= len(self.tokens):
            return None
        tok = self.tokens[self.pos]
        self.pos += 1
        return tok

    def _read_raw_braced(self) -> str:
        """Read balanced {...} content as raw LaTeX text."""
        self._skip_ws()
        tok = self._peek(skip_ws=False)
        if tok != "{":
            single = self._consume(skip_ws=False)
            return single or ""
        self._consume(skip_ws=False)
        depth = 1
        buf: list[str] = []
        while self.pos < len(self.tokens) and depth > 0:
            cur = self.tokens[self.pos]
            self.pos += 1
            if cur == "{":
                depth += 1
                buf.append(cur)
            elif cur == "}":
                depth -= 1
                if depth > 0:
                    buf.append(cur)
            else:
                buf.append(cur)
        return "".join(buf)

    def _read_optional_bracket(self) -> str | None:
        """Read optional [...] argument as raw LaTeX text."""
        if self._peek() != "[":
            return None
        self._consume()
        depth = 1
        buf: list[str] = []
        while self.pos < len(self.tokens) and depth > 0:
            cur = self.tokens[self.pos]
            self.pos += 1
            if cur == "[":
                depth += 1
                buf.append(cur)
            elif cur == "]":
                depth -= 1
                if depth > 0:
                    buf.append(cur)
            else:
                buf.append(cur)
        return "".join(buf)

    def _read_raw_env_body(self, env_name: str) -> str:
        """Read raw LaTeX body until the matching \\end{env_name} with nesting tracking."""
        depth = 1
        buf: list[str] = []
        while self.pos < len(self.tokens) and depth > 0:
            cur = self.tokens[self.pos]
            if cur in (r"\begin", r"\end"):
                save = self.pos
                self.pos += 1
                name = self._read_raw_braced().strip()
                if cur == r"\begin" and name == env_name:
                    depth += 1
                    buf.extend(self.tokens[save : self.pos])
                elif cur == r"\end" and name == env_name:
                    depth -= 1
                    if depth > 0:
                        buf.extend(self.tokens[save : self.pos])
                else:
                    buf.extend(self.tokens[save : self.pos])
            else:
                buf.append(cur)
                self.pos += 1
        return "".join(buf)

    def _read_delimiter(self) -> str:
        tok = self._consume()
        if tok is None or tok == ".":
            return ""
        if tok.startswith("\\"):
            cmd = tok[1:]
            if cmd in _OP_SYMBOLS:
                return _OP_SYMBOLS[cmd]
            return cmd
        return tok

    def _subparser(self, raw: str, display: bool | None = None) -> str:
        sub = _MathParser(_tokenize_tex(raw), display=self.display if display is None else display)
        res = sub.parse()
        self.plain_parts.extend(sub.plain_parts)
        return res

    def _parse_arg(self, display: bool | None = None) -> str:
        self._skip_ws()
        tok = self._peek(skip_ws=False)
        if tok is None:
            return "<mrow></mrow>"
        if tok == "{":
            raw = self._read_raw_braced()
            return self._subparser(raw, display=display)
        atom, _kind = self._parse_atom()
        return atom

    def _render_text_with_math(self, raw: str, css_class: str = "") -> str:
        parts: list[str] = []
        last = 0
        for match in _NESTED_INLINE_MATH_RE.finditer(raw):
            if match.start() > last:
                chunk = raw[last : match.start()]
                self._note(chunk)
                parts.append(_mtext_node(chunk, css_class))
            tex_inner = match.group(1) if match.group(1) is not None else match.group(2)
            parts.append(self._subparser(tex_inner or "", display=False))
            last = match.end()
        if last < len(raw):
            tail = raw[last:]
            self._note(tail)
            parts.append(_mtext_node(tail, css_class))
        if not parts:
            return "<mtext></mtext>"
        return parts[0] if len(parts) == 1 else f"<mrow>{''.join(parts)}</mrow>"

    def _split_env_rows(self, raw: str) -> list[list[str]]:
        """Split matrix/align/cases body into rows (\\\\) and cells (&) respecting nesting."""
        tokens = _tokenize_tex(raw)
        rows: list[list[str]] = []
        cur_row: list[str] = []
        cur_cell: list[str] = []
        brace_depth = 0
        env_depth = 0
        i = 0

        while i < len(tokens):
            tok = tokens[i]
            if tok == "{":
                brace_depth += 1
                cur_cell.append(tok)
            elif tok == "}":
                brace_depth = max(0, brace_depth - 1)
                cur_cell.append(tok)
            elif tok == r"\begin":
                env_depth += 1
                cur_cell.append(tok)
            elif tok == r"\end":
                env_depth = max(0, env_depth - 1)
                cur_cell.append(tok)
            elif brace_depth == 0 and env_depth == 0 and tok == "&":
                cur_row.append("".join(cur_cell).strip())
                cur_cell = []
            elif brace_depth == 0 and env_depth == 0 and tok == r"\\":
                cur_row.append("".join(cur_cell).strip())
                rows.append(cur_row)
                cur_row = []
                cur_cell = []
                # Skip optional row spacing like \\[4pt]
                rest = "".join(tokens[i + 1 :])
                opt_m = _ROW_BREAK_OPT_RE.match(rest)
                if opt_m:
                    consumed = 0
                    target = len(opt_m.group(0))
                    while i + 1 < len(tokens) and consumed < target:
                        i += 1
                        consumed += len(tokens[i])
            elif brace_depth == 0 and env_depth == 0 and tok == r"\cr":
                cur_row.append("".join(cur_cell).strip())
                rows.append(cur_row)
                cur_row = []
                cur_cell = []
            else:
                cur_cell.append(tok)
            i += 1

        tail = "".join(cur_cell).strip()
        if tail or cur_row:
            cur_row.append(tail)
            rows.append(cur_row)
        return [r for r in rows if any(cell for cell in r)]

    def _parse_environment(self, env_name: str, body_raw: str) -> str:
        # Matrix environments
        if env_name in _MATRIX_ENVS:
            ldelim, rdelim = _MATRIX_ENVS[env_name]
            rows = self._split_env_rows(body_raw)
            tr_html: list[str] = []
            for row in rows:
                tds = "".join(f"<mtd>{self._subparser(cell, display=False)}</mtd>" for cell in row)
                tr_html.append(f"<mtr>{tds}</mtr>")
            cls = "org-math-smallmatrix" if env_name == "smallmatrix" else "org-math-matrix"
            table = f'<mtable class="{cls}">{"".join(tr_html)}</mtable>'
            if ldelim or rdelim:
                left = f'<mo stretchy="true">{_esc(ldelim)}</mo>' if ldelim else ""
                right = f'<mo stretchy="true">{_esc(rdelim)}</mo>' if rdelim else ""
                return f"<mrow>{left}{table}{right}</mrow>"
            return table

        # Cases environment
        if env_name in _CASES_ENVS:
            rows = self._split_env_rows(body_raw)
            tr_html = []
            use_disp = env_name == "dcases"
            for row in rows:
                tds = "".join(
                    f"<mtd>{self._subparser(cell, display=use_disp)}</mtd>" for cell in row
                )
                tr_html.append(f"<mtr>{tds}</mtr>")
            table = f'<mtable class="org-math-cases">{"".join(tr_html)}</mtable>'
            return f'<mrow><mo stretchy="true">{{</mo>{table}</mrow>'

        # Array environment with {colspec}
        if env_name == "array":
            spec_parser = _MathParser(_tokenize_tex(body_raw), display=False)
            colspec = spec_parser._read_raw_braced()
            aligns = [
                {"l": "left", "c": "center", "r": "right"}[ch]
                for ch in colspec
                if ch in ("l", "c", "r")
            ]
            rest = "".join(spec_parser.tokens[spec_parser.pos :])
            rows = self._split_env_rows(rest)
            tr_html = []
            for row in rows:
                tds: list[str] = []
                for idx, cell in enumerate(row):
                    align = aligns[idx] if idx < len(aligns) else "center"
                    tds.append(
                        f'<mtd style="text-align:{align}">'
                        f"{self._subparser(cell, display=False)}</mtd>"
                    )
                tr_html.append(f"<mtr>{''.join(tds)}</mtr>")
            return f'<mtable class="org-math-array">{"".join(tr_html)}</mtable>'

        # Align / split / eqnarray
        if env_name in _ALIGN_ENVS:
            rows = self._split_env_rows(body_raw)
            tr_html = []
            for row in rows:
                tds = "".join(
                    f"<mtd>{self._subparser(cell, display=True)}</mtd>" for cell in row
                )
                tr_html.append(f"<mtr>{tds}</mtr>")
            return f'<mtable class="org-math-align">{"".join(tr_html)}</mtable>'

        # Gather / multline
        if env_name in _GATHER_ENVS:
            rows = self._split_env_rows(body_raw)
            tr_html = []
            for row in rows:
                joined = " ".join(c for c in row if c)
                tr_html.append(f"<mtr><mtd>{self._subparser(joined, display=True)}</mtd></mtr>")
            return f'<mtable class="org-math-gather">{"".join(tr_html)}</mtable>'

        # equation / equation* / displaymath / math / subequations
        return self._subparser(body_raw, display=env_name != "math")

    def _parse_font_cmd(self, style: str, raw_arg: str) -> str:
        # Handle simple alphabetic/numeric runs cleanly with Unicode math alphanumerics.
        if re.fullmatch(r"[A-Za-z0-9 ]+", raw_arg):
            mapped = _apply_math_font(raw_arg, style)
            self._note(raw_arg)
            if style == "rm":
                return f'<mi mathvariant="normal">{_esc(mapped)}</mi>'
            if style == "it":
                return f"<mi>{_esc(mapped)}</mi>"
            if raw_arg.isdigit():
                return f"<mn>{_esc(mapped)}</mn>"
            return f"<mi>{_esc(mapped)}</mi>"

        # Fallback: render inner expression, applying font class for bold/roman/etc.
        inner = self._subparser(raw_arg, display=False)
        if style == "bf":
            return f'<mrow class="org-mtext-bold">{inner}</mrow>'
        if style == "tt":
            return f'<mrow class="org-mtext-mono">{inner}</mrow>'
        return inner

    def _parse_atom(self) -> tuple[str, str]:
        """Parse one atom and return (mathml_html, kind)."""
        self._skip_ws()
        tok = self._consume(skip_ws=False)
        if tok is None:
            return "", "empty"

        if tok == "{":
            # Group expression until matching }
            buf: list[str] = []
            depth = 1
            while self.pos < len(self.tokens) and depth > 0:
                cur = self.tokens[self.pos]
                self.pos += 1
                if cur == "{":
                    depth += 1
                    buf.append(cur)
                elif cur == "}":
                    depth -= 1
                    if depth > 0:
                        buf.append(cur)
                else:
                    buf.append(cur)
            return self._subparser("".join(buf)), "group"

        if tok == "}":
            return "", "empty"

        # Numbers (merge contiguous digits and decimal point)
        if tok.isdigit():
            num_chars = [tok]
            while self.pos < len(self.tokens):
                nxt = self.tokens[self.pos]
                if nxt.isdigit():
                    num_chars.append(nxt)
                    self.pos += 1
                elif nxt == "." and self.pos + 1 < len(self.tokens) and self.tokens[self.pos + 1].isdigit():
                    num_chars.append(nxt)
                    self.pos += 1
                else:
                    break
            num = "".join(num_chars)
            self._note(num)
            return f"<mn>{_esc(num)}</mn>", "atom"

        # Single ASCII letter identifier
        if len(tok) == 1 and tok.isalpha():
            self._note(tok)
            return f"<mi>{_esc(tok)}</mi>", "atom"

        # Common punctuation / operators
        if tok in "+-−*/=<>!.,:;()[]|":
            glyph = "−" if tok == "-" else tok
            self._note(tok)
            return f"<mo>{_esc(glyph)}</mo>", "atom"

        if tok == "~":
            return '<mspace width="0.25em"/>', "space"

        if not tok.startswith("\\"):
            self._note(tok)
            if tok.isalnum():
                return f"<mi>{_esc(tok)}</mi>", "atom"
            return f"<mo>{_esc(tok)}</mo>", "atom"

        # Command token starting with '\'
        cmd = tok[1:]

        if cmd in _STYLE_SWITCH_CMDS:
            return "", "switch"

        if cmd in _SPACING_CMDS:
            return f'<mspace width="{_SPACING_CMDS[cmd]}"/>', "space"

        if cmd in _DELIM_SIZE_CMDS:
            delim = self._read_delimiter()
            if not delim:
                return "", "space"
            size = _DELIM_SIZE_CMDS[cmd]
            self._note(delim)
            return f'<mo stretchy="true" minsize="{size}">{_esc(delim)}</mo>', "atom"

        if cmd == "left":
            ldelim = self._read_delimiter()
            # Read tokens until matching \right
            depth = 1
            inner_toks: list[str] = []
            while self.pos < len(self.tokens) and depth > 0:
                cur = self.tokens[self.pos]
                if cur == r"\left":
                    depth += 1
                    inner_toks.append(cur)
                    self.pos += 1
                elif cur == r"\right":
                    depth -= 1
                    self.pos += 1
                    if depth > 0:
                        inner_toks.append(cur)
                else:
                    inner_toks.append(cur)
                    self.pos += 1
            rdelim = self._read_delimiter() if depth == 0 else ""
            sub = _MathParser(inner_toks, display=self.display)
            inner_html = sub.parse()
            self.plain_parts.extend(sub.plain_parts)
            left_html = f'<mo stretchy="true">{_esc(ldelim)}</mo>' if ldelim else ""
            right_html = f'<mo stretchy="true">{_esc(rdelim)}</mo>' if rdelim else ""
            return f"<mrow>{left_html}{inner_html}{right_html}</mrow>", "atom"

        if cmd == "right":
            self._read_delimiter()
            return "", "empty"

        if cmd == "begin":
            env_name = self._read_raw_braced().strip()
            body_raw = self._read_raw_env_body(env_name)
            return self._parse_environment(env_name, body_raw), "atom"

        if cmd == "end":
            self._read_raw_braced()
            return "", "empty"

        if cmd in ("frac", "dfrac", "tfrac", "cfrac"):
            disp = True if cmd in ("dfrac", "cfrac") else (False if cmd == "tfrac" else None)
            num = self._parse_arg(display=disp)
            den = self._parse_arg(display=disp)
            return f"<mfrac>{num}{den}</mfrac>", "atom"

        if cmd in ("binom", "dbinom", "tbinom"):
            disp = True if cmd == "dbinom" else (False if cmd == "tbinom" else None)
            top = self._parse_arg(display=disp)
            bot = self._parse_arg(display=disp)
            return (
                '<mrow><mo stretchy="true">(</mo>'
                f'<mfrac linethickness="0">{top}{bot}</mfrac>'
                '<mo stretchy="true">)</mo></mrow>'
            ), "atom"

        if cmd == "sqrt":
            degree = self._read_optional_bracket()
            radicand = self._parse_arg()
            if degree is not None:
                deg_html = self._subparser(degree, display=False)
                return f"<mroot>{radicand}{deg_html}</mroot>", "atom"
            return f"<msqrt>{radicand}</msqrt>", "atom"

        if cmd in _UNDEROVER_BIGOPS:
            glyph = _UNDEROVER_BIGOPS[cmd]
            self._note(glyph)
            return f'<mo largeop="true">{glyph}</mo>', "bigop"

        if cmd in _INTEGRAL_OPS:
            glyph = _INTEGRAL_OPS[cmd]
            self._note(glyph)
            return f'<mo largeop="true">{glyph}</mo>', "integral"

        if cmd in _LIMIT_FUNCS:
            label = _LIMIT_FUNCS[cmd]
            self._note(label)
            return f"<mo>{_esc(label)}</mo>", "bigop"

        if cmd in _PLAIN_FUNCS:
            self._note(cmd)
            return f"<mi>{_esc(cmd)}</mi>", "atom"

        if cmd == "operatorname":
            is_star = False
            if self._peek() == "*":
                self._consume()
                is_star = True
            raw = self._read_raw_braced()
            self._note(raw)
            if is_star:
                return f"<mo>{_esc(raw)}</mo>", "bigop"
            return f'<mi mathvariant="normal">{_esc(raw)}</mi>', "atom"

        if cmd == "bmod":
            self._note("mod")
            return '<mo lspace="0.22em" rspace="0.22em">mod</mo>', "atom"

        if cmd == "pmod":
            arg = self._parse_arg(display=False)
            self._note("mod")
            return (
                '<mrow><mspace width="0.5em"/><mo>(</mo>'
                f'<mi mathvariant="normal">mod</mi><mspace width="0.22em"/>{arg}'
                "<mo>)</mo></mrow>"
            ), "atom"

        if cmd in _ACCENTS:
            pos_kind, glyph = _ACCENTS[cmd]
            base = self._parse_arg()
            tag = "mover" if pos_kind == "over" else "munder"
            accent_attr = ' accent="true"' if pos_kind == "over" else ' accentunder="true"'
            stretchy = ' stretchy="true"' if cmd in (
                "widehat", "widetilde", "overline", "underline", "overrightarrow",
                "overleftarrow", "overbrace", "underbrace",
            ) else ""
            return f"<{tag}{accent_attr}>{base}<mo{stretchy}>{_esc(glyph)}</mo></{tag}>", "accent"

        if cmd in ("overset", "stackrel"):
            top = self._parse_arg(display=False)
            base = self._parse_arg()
            return f"<mover>{base}{top}</mover>", "atom"

        if cmd == "underset":
            bot = self._parse_arg(display=False)
            base = self._parse_arg()
            return f"<munder>{base}{bot}</munder>", "atom"

        if cmd in ("xrightarrow", "xleftarrow"):
            below = self._read_optional_bracket()
            above = self._parse_arg(display=False)
            arrow = "→" if cmd == "xrightarrow" else "←"
            if below is not None:
                bot_html = self._subparser(below, display=False)
                return f'<munderover><mo stretchy="true">{arrow}</mo>{bot_html}{above}</munderover>', "atom"
            return f'<mover><mo stretchy="true">{arrow}</mo>{above}</mover>', "atom"

        if cmd == "boxed":
            inner = self._parse_arg()
            return f'<menclose notation="box" class="org-math-boxed">{inner}</menclose>', "atom"

        if cmd in ("cancel", "bcancel"):
            inner = self._parse_arg()
            notation = "downdiagonalstrike" if cmd == "bcancel" else "updiagonalstrike"
            return f'<menclose notation="{notation}" class="org-math-cancel">{inner}</menclose>', "atom"

        if cmd == "phantom":
            inner = self._parse_arg()
            return f"<mphantom>{inner}</mphantom>", "atom"

        if cmd in _TEXT_CMDS:
            raw = self._read_raw_braced()
            return self._render_text_with_math(raw, css_class=_TEXT_CMDS[cmd]), "atom"

        if cmd in _FONT_CMDS:
            raw = self._read_raw_braced()
            return self._parse_font_cmd(_FONT_CMDS[cmd], raw), "atom"

        if cmd in ("color", "textcolor"):
            color = self._read_raw_braced().strip()
            inner = self._parse_arg()
            if re.fullmatch(r"[A-Za-z]+|#[0-9A-Fa-f]{3,6}", color):
                return f'<mstyle mathcolor="{color}">{inner}</mstyle>', "atom"
            return inner, "atom"

        if cmd in _IDENT_SYMBOLS:
            glyph = _IDENT_SYMBOLS[cmd]
            self._note(glyph)
            return f"<mi>{glyph}</mi>", "atom"

        if cmd in _OP_SYMBOLS:
            glyph = _OP_SYMBOLS[cmd]
            self._note(glyph)
            return f"<mo>{_esc(glyph)}</mo>", "atom"

        if cmd == "\\":
            return "<mspace linebreak=\"newline\"/>", "space"

        # Graceful fallback for unknown commands
        self._note(tok)
        return f'<mi class="org-math-cmd">{_esc(tok)}</mi>', "atom"

    def _parse_atom_with_scripts(self) -> str:
        base, kind = self._parse_atom()
        if not base:
            return ""

        sub_html: str | None = None
        sup_html: str | None = None
        prime_count = 0
        limits_override: bool | None = None

        while True:
            nxt = self._peek()
            if nxt == r"\limits":
                self._consume()
                limits_override = True
            elif nxt == r"\nolimits":
                self._consume()
                limits_override = False
            elif nxt == "'":
                self._consume()
                prime_count += 1
            elif nxt == "_":
                self._consume()
                sub_html = self._parse_arg(display=False)
            elif nxt == "^":
                self._consume()
                sup_html = self._parse_arg(display=False)
            else:
                break

        if prime_count > 0:
            primes = "′" * prime_count
            prime_el = f"<mo>{primes}</mo>"
            if sup_html is None:
                sup_html = prime_el
            else:
                sup_html = f"<mrow>{prime_el}{sup_html}</mrow>"

        if sub_html is None and sup_html is None:
            return base

        use_underover = (
            limits_override
            if limits_override is not None
            else (self.display and kind == "bigop")
        )
        if kind == "integral" and limits_override is None:
            use_underover = False

        if use_underover:
            if sub_html is not None and sup_html is not None:
                return f"<munderover>{base}{sub_html}{sup_html}</munderover>"
            if sub_html is not None:
                return f"<munder>{base}{sub_html}</munder>"
            return f"<mover>{base}{sup_html}</mover>"

        if sub_html is not None and sup_html is not None:
            return f"<msubsup>{base}{sub_html}{sup_html}</msubsup>"
        if sub_html is not None:
            return f"<msub>{base}{sub_html}</msub>"
        return f"<msup>{base}{sup_html}</msup>"

    def parse(self) -> str:
        # Check for top-level TeX infix operators (\over, \atop, \choose).
        start_pos = self.pos
        depth = 0
        infix_idx: int | None = None
        infix_cmd: str | None = None
        i = self.pos
        while i < len(self.tokens):
            tok = self.tokens[i]
            if tok == "{" or tok == r"\left" or tok == r"\begin":
                depth += 1
            elif tok == "}" or tok == r"\right" or tok == r"\end":
                depth = max(0, depth - 1)
            elif depth == 0 and tok in _INFIX_CMDS:
                infix_idx = i
                infix_cmd = tok
                break
            i += 1

        if infix_idx is not None and infix_cmd is not None:
            num_toks = self.tokens[start_pos:infix_idx]
            den_toks = self.tokens[infix_idx + 1 :]
            self.pos = len(self.tokens)
            num_p = _MathParser(num_toks, display=self.display)
            den_p = _MathParser(den_toks, display=self.display)
            num_html = num_p.parse()
            den_html = den_p.parse()
            self.plain_parts.extend(num_p.plain_parts)
            self.plain_parts.extend(den_p.plain_parts)
            if infix_cmd == r"\over":
                return f"<mfrac>{num_html}{den_html}</mfrac>"
            if infix_cmd == r"\atop":
                return f'<mfrac linethickness="0">{num_html}{den_html}</mfrac>'
            return (
                '<mrow><mo stretchy="true">(</mo>'
                f'<mfrac linethickness="0">{num_html}{den_html}</mfrac>'
                '<mo stretchy="true">)</mo></mrow>'
            )

        items: list[str] = []
        while self.pos < len(self.tokens):
            self._skip_ws()
            if self.pos >= len(self.tokens):
                break
            if self.tokens[self.pos] == "}":
                break
            rendered = self._parse_atom_with_scripts()
            if rendered:
                items.append(rendered)

        if not items:
            return "<mrow></mrow>"
        if len(items) == 1:
            return items[0]
        return f"<mrow>{''.join(items)}</mrow>"


def latex_to_mathml(
    tex: str,
    *,
    display: bool = False,
    env: str | None = None,
    eq_counter: list[int] | None = None,
) -> tuple[str, str | None, str]:
    """Compile a LaTeX math string to MathML Core.

    Returns (math_element_html, tag_text_or_none, plain_text_summary).
    """
    cleaned = _strip_comments(tex).strip()

    explicit_tag: str | None = None
    tag_match = _TAG_RE.search(cleaned)
    if tag_match:
        explicit_tag = tag_match.group(2).strip()
        cleaned = _TAG_RE.sub("", cleaned)

    has_nonumber = bool(_NONUM_RE.search(cleaned))
    cleaned = _NONUM_RE.sub("", cleaned)
    cleaned = _LABEL_RE.sub("", cleaned).strip()

    effective_env = env
    outer_match = _OUTER_ENV_RE.match(cleaned)
    if outer_match and effective_env is None:
        outer_name = outer_match.group(1)
        if outer_name in IS_MATH_ENV:
            effective_env = outer_name
            cleaned = outer_match.group(2).strip()
    elif outer_match and effective_env == outer_match.group(1):
        cleaned = outer_match.group(2).strip()

    tag_text = explicit_tag
    if (
        tag_text is None
        and not has_nonumber
        and effective_env in _NUMBERED_ENVS
        and eq_counter is not None
    ):
        eq_counter[0] += 1
        tag_text = str(eq_counter[0])

    parser = _MathParser(_tokenize_tex(cleaned), display=display)
    if effective_env is not None and effective_env in IS_MATH_ENV:
        inner_mathml = parser._parse_environment(effective_env, cleaned)
    else:
        inner_mathml = parser.parse()

    disp_attr = "block" if display else "inline"
    math_html = f'<math xmlns="{_MATHML_NS}" display="{disp_attr}">{inner_mathml}</math>'
    plain_summary = " ".join(parser.plain_parts)
    return math_html, tag_text, plain_summary


# --- Org-mode math rendering & inline stashing helpers ---


def _highlight_plain(raw_text: str, pattern: re.Pattern[str] | None) -> str:
    if pattern is None or not raw_text:
        return html.escape(raw_text, quote=False)
    out: list[str] = []
    pos = 0
    for match in pattern.finditer(raw_text):
        if match.start() > pos:
            out.append(html.escape(raw_text[pos : match.start()], quote=False))
        out.append(f'<mark class="org-hit">{html.escape(match.group(0), quote=False)}</mark>')
        pos = match.end()
    if pos < len(raw_text):
        out.append(html.escape(raw_text[pos:], quote=False))
    return "".join(out)


def _wrap_search_hit(
    html_snippet: str,
    raw_tex: str,
    plain_text: str,
    highlight_re: re.Pattern[str] | None,
) -> str:
    """Wrap the outer math container in <mark> without touching <math> internals."""
    if highlight_re is None:
        return html_snippet
    if highlight_re.search(raw_tex) or highlight_re.search(plain_text):
        return f'<mark class="org-hit">{html_snippet}</mark>'
    return html_snippet


def render_math_span(
    tex: str,
    *,
    display: bool,
    latex_mode: str,
    highlight_re: re.Pattern[str] | None = None,
) -> str:
    """Render an inline or single-line display LaTeX fragment."""
    if latex_mode == "verbatim":
        return f'<code class="org-math-verbatim">{_highlight_plain(tex, highlight_re)}</code>'
    mathml, tag_text, plain_summary = latex_to_mathml(tex, display=display)
    cls = "org-math org-math-display" if display else "org-math"
    tag_html = f' <span class="org-eq-tag">({_esc(tag_text)})</span>' if tag_text else ""
    snippet = f'<span class="{cls}">{mathml}{tag_html}</span>'
    return _wrap_search_hit(snippet, tex, plain_summary, highlight_re)


def render_math_block(
    tex: str,
    *,
    env: str | None,
    latex_mode: str,
    eq_counter: list[int] | None = None,
    highlight_re: re.Pattern[str] | None = None,
) -> str:
    """Render a block-level LaTeX math expression or environment."""
    if latex_mode == "verbatim":
        raw_display = tex.strip()
        if env is not None and not _OUTER_ENV_RE.match(raw_display):
            raw_display = f"\\begin{{{env}}}\n{raw_display}\n\\end{{{env}}}"
        return f'<pre class="org-code org-math-verbatim"><code>{_highlight_plain(raw_display, highlight_re)}</code></pre>'
    mathml, tag_text, plain_summary = latex_to_mathml(
        tex,
        display=True,
        env=env,
        eq_counter=eq_counter,
    )
    tag_html = f'<span class="org-eq-tag">({_esc(tag_text)})</span>' if tag_text else ""
    snippet = (
        f'<div class="org-math-block">'
        f'<div class="org-math-block-inner">{mathml}</div>{tag_html}</div>'
    )
    return _wrap_search_hit(snippet, tex, plain_summary, highlight_re)


_INLINE_EXPORT_LATEX_RE = re.compile(r"@@latex:(.+?)@@", re.DOTALL | re.IGNORECASE)
_DOUBLE_DOLLAR_RE = re.compile(r"(?<!\\)\$\$(.+?)(?<!\\)\$\$", re.DOTALL)
_BRACKET_MATH_RE = re.compile(r"\\\[(.+?)\\\]", re.DOTALL)
_PAREN_MATH_RE = re.compile(r"\\\((.+?)\\\)", re.DOTALL)
_INLINE_ENV_RE = re.compile(r"\\begin\{([A-Za-z]+\*?)\}(.+?)\\end\{\1\}", re.DOTALL)
_INLINE_DOLLAR_RE = re.compile(
    r"(?<![\\$\w])\$(?!\s|\$)((?:\\.|[^\$\\\n])+?(?:\n(?:\\.|[^\$\\\n])+?){0,2})(?<![\s\\\$])\$(?=$|\s|[.,;:!?'\"\)}\[\]])"
)
_ESCAPED_DOLLAR_RE = re.compile(r"\\\$")
_ORG_ENTITY_RE = re.compile(r"(?<!\\)\\([A-Za-z]+[0-9]*)(?:(\{\})|(?![A-Za-z0-9]))")


def stash_inline_latex(
    text: str,
    *,
    latex_mode: str,
    highlight_re: re.Pattern[str] | None,
    stash_math: Callable[[str], str],
) -> str:
    """Detect inline Org-LaTeX fragments and Org entities, stashing rendered HTML."""
    if latex_mode == "off" or not text:
        return text

    def _sub_export(match: re.Match[str]) -> str:
        inner = match.group(1).strip()
        if not inner:
            return match.group(0)
        return stash_math(
            render_math_span(inner, display=False, latex_mode=latex_mode, highlight_re=highlight_re)
        )

    def _sub_display(match: re.Match[str]) -> str:
        inner = match.group(1)
        return stash_math(
            render_math_span(inner, display=True, latex_mode=latex_mode, highlight_re=highlight_re)
        )

    def _sub_inline(match: re.Match[str]) -> str:
        inner = match.group(1)
        return stash_math(
            render_math_span(inner, display=False, latex_mode=latex_mode, highlight_re=highlight_re)
        )

    def _sub_env(match: re.Match[str]) -> str:
        env_name, inner = match.group(1), match.group(2)
        if env_name not in IS_MATH_ENV:
            return match.group(0)
        if latex_mode == "verbatim":
            rendered = render_math_span(
                match.group(0), display=False, latex_mode=latex_mode, highlight_re=highlight_re
            )
            return stash_math(rendered)
        mathml, tag_text, plain_summary = latex_to_mathml(inner, display=False, env=env_name)
        tag_html = f' <span class="org-eq-tag">({_esc(tag_text)})</span>' if tag_text else ""
        snippet = f'<span class="org-math">{mathml}{tag_html}</span>'
        return stash_math(_wrap_search_hit(snippet, inner, plain_summary, highlight_re))

    def _sub_escaped_dollar(_match: re.Match[str]) -> str:
        return stash_math(f'<span class="org-entity">{_highlight_plain("$", highlight_re)}</span>')

    def _sub_entity(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in _ORG_ENTITIES:
            return match.group(0)
        symbol = _ORG_ENTITIES[name]
        # Highlight matches against either rendered glyph or entity name.
        rendered = _highlight_plain(symbol, highlight_re)
        if highlight_re is not None and '<mark class="org-hit">' not in rendered:
            if highlight_re.search(name):
                rendered = f'<mark class="org-hit">{html.escape(symbol, quote=False)}</mark>'
        return stash_math(f'<span class="org-entity">{rendered}</span>')

    working = _INLINE_EXPORT_LATEX_RE.sub(_sub_export, text)
    working = _DOUBLE_DOLLAR_RE.sub(_sub_display, working)
    working = _BRACKET_MATH_RE.sub(_sub_display, working)
    working = _PAREN_MATH_RE.sub(_sub_inline, working)
    working = _INLINE_ENV_RE.sub(_sub_env, working)
    working = _INLINE_DOLLAR_RE.sub(_sub_inline, working)
    working = _ESCAPED_DOLLAR_RE.sub(_sub_escaped_dollar, working)
    working = _ORG_ENTITY_RE.sub(_sub_entity, working)
    return working


# --- #+ATTR_LaTeX & affiliated keyword helpers ---

_PLIST_KEY_RE = re.compile(r":([A-Za-z0-9_-]+)")
_LEGACY_KV_RE = re.compile(r"([A-Za-z0-9_-]+)\s*=\s*(\S+)")
_REL_TEX_DIM_RE = re.compile(
    r"^\s*(\d*\.?\d+)?\s*\\(?:textwidth|linewidth|columnwidth|hsize|paperwidth)\s*$"
)
_EXPLICIT_DIM_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(pt|px|cm|mm|in|em|rem|ex|%)\s*$")
_STAR_REPEAT_RE = re.compile(r"\*\{(\d+)\}\{([^{}]*)\}")
_TBLR_COLSPEC_RE = re.compile(r"colspec\s*=\s*\{([^{}]*)\}", re.IGNORECASE)
_TBLR_COL_OVERRIDE_RE = re.compile(r"column\{(\d+)\}\s*=\s*\{([^{}]*)\}", re.IGNORECASE)

_LATEX_FONT_SIZES: dict[str, str] = {
    "tiny": "10px",
    "scriptsize": "11px",
    "footnotesize": "12px",
    "small": "13px",
    "normalsize": "14px",
    "large": "16px",
    "Large": "18px",
    "LARGE": "20px",
    "huge": "22px",
    "Huge": "24px",
}


@dataclass
class AffiliatedAttrs:
    """Accumulated affiliated keywords (#+ATTR_LaTeX, #+CAPTION, #+NAME) for the next block."""

    latex: dict[str, str] = field(default_factory=dict)
    caption: str | None = None
    name: str | None = None

    def is_empty(self) -> bool:
        """Return True when no affiliated attributes or captions are attached."""
        return not self.latex and not self.caption and not self.name


def parse_org_plist(raw: str) -> dict[str, str]:
    """Parse an Org #+ATTR_LaTeX plist line (depth-aware) with Org <8 key=val fallback."""
    keys: list[tuple[int, int, str]] = []
    in_quote = False
    paren_depth = 0
    bracket_depth = 0
    brace_depth = 0
    i = 0
    length = len(raw)

    while i < length:
        ch = raw[i]
        if in_quote:
            if ch == "\\" and i + 1 < length:
                i += 2
                continue
            if ch == '"':
                in_quote = False
            i += 1
            continue

        if ch == "\\" and i + 1 < length:
            i += 2
            continue
        if ch == '"':
            in_quote = True
            i += 1
            continue
        if ch == "(":
            paren_depth += 1
            i += 1
            continue
        if ch == ")":
            paren_depth = max(0, paren_depth - 1)
            i += 1
            continue
        if ch == "[":
            bracket_depth += 1
            i += 1
            continue
        if ch == "]":
            bracket_depth = max(0, bracket_depth - 1)
            i += 1
            continue
        if ch == "{":
            brace_depth += 1
            i += 1
            continue
        if ch == "}":
            brace_depth = max(0, brace_depth - 1)
            i += 1
            continue

        if (
            ch == ":"
            and paren_depth == 0
            and bracket_depth == 0
            and brace_depth == 0
            and (i == 0 or raw[i - 1].isspace())
        ):
            match = _PLIST_KEY_RE.match(raw, i)
            if match:
                end = match.end()
                if end == length or raw[end].isspace():
                    keys.append((i, end, match.group(1).lower()))
                    i = end
                    continue
        i += 1

    result: dict[str, str] = {}
    if keys:
        for idx, (_start, end, key) in enumerate(keys):
            next_start = keys[idx + 1][0] if idx + 1 < len(keys) else length
            val = raw[end:next_start].strip()
            if len(val) >= 2 and val[0] == '"' and val[-1] == '"':
                val = val[1:-1].replace('\\"', '"')
            result[key] = val
        return result

    # Legacy Org <8 fallback (e.g. align=|l|c|r|)
    for match in _LEGACY_KV_RE.finditer(raw):
        result[match.group(1).lower()] = match.group(2).strip()
    return result


def latex_dim_to_css(raw: str | None) -> str | None:
    """Convert safe LaTeX dimensions (e.g. 0.8\\textwidth, 5cm, 0.8pt) to CSS lengths."""
    if not raw:
        return None
    rel_match = _REL_TEX_DIM_RE.match(raw)
    if rel_match:
        factor_str = rel_match.group(1)
        factor = float(factor_str) if factor_str else 1.0
        pct = max(5.0, min(100.0, factor * 100.0))
        return f"{pct:g}%"
    exp_match = _EXPLICIT_DIM_RE.match(raw)
    if exp_match:
        return f"{exp_match.group(1)}{exp_match.group(2)}"
    return None


def latex_fontsize_to_css(raw: str | None) -> str | None:
    """Convert LaTeX font size switches (e.g. \\small, footnotesize) to CSS font-size."""
    if not raw:
        return None
    token = raw.strip().strip("{}").lstrip("\\").strip()
    return _LATEX_FONT_SIZES.get(token)


def _strip_brace_groups(text: str) -> str:
    """Remove balanced {...} groups from a LaTeX tabular column specification."""
    out: list[str] = []
    depth = 0
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            if depth == 0:
                out.append(ch)
                out.append(text[i + 1])
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(0, depth - 1)
        elif depth == 0:
            out.append(ch)
        i += 1
    return "".join(out)


def parse_latex_table_align(raw: str | None) -> tuple[list[str], bool]:
    """Parse LaTeX tabular/tabularray :align specs into (alignments, has_vlines)."""
    if not raw or not raw.strip():
        return [], False

    raw_str = raw.strip()
    has_vlines = "vlines" in raw_str.lower()
    colspec = raw_str

    tblr_spec = _TBLR_COLSPEC_RE.search(raw_str)
    if tblr_spec:
        colspec = tblr_spec.group(1)

    def _expand_star(match: re.Match[str]) -> str:
        count = min(int(match.group(1)), 50)
        return match.group(2) * count

    for _ in range(5):
        expanded = _STAR_REPEAT_RE.sub(_expand_star, colspec)
        if expanded == colspec:
            break
        colspec = expanded

    stripped = _strip_brace_groups(colspec)
    if "|" in stripped:
        has_vlines = True

    alignments: list[str] = []
    # Skip tabularray key=value settings if no colspec={...} was present.
    if tblr_spec or ("=" not in raw_str and "," not in raw_str):
        i = 0
        while i < len(stripped):
            ch = stripped[i]
            if ch in ("@", "!", ">", "<"):
                i += 1
                continue
            if ch in ("l", "p", "m", "b", "X"):
                alignments.append("left")
            elif ch == "c":
                alignments.append("center")
            elif ch in ("r", "S", "d"):
                alignments.append("right")
            i += 1

    # Apply tabularray column{k}={l|c|r} or column{k}={halign=l} overrides.
    for match in _TBLR_COL_OVERRIDE_RE.finditer(raw_str):
        col_idx = int(match.group(1)) - 1
        if col_idx < 0 or col_idx >= 50:
            continue
        spec_val = match.group(2).strip().lower()
        halign_m = re.search(r"halign\s*=\s*([lcr])", spec_val)
        align_ch = halign_m.group(1) if halign_m else (spec_val if spec_val in ("l", "c", "r") else None)
        if align_ch is None:
            continue
        mapped = {"l": "left", "c": "center", "r": "right"}[align_ch]
        while len(alignments) <= col_idx:
            alignments.append("left")
        alignments[col_idx] = mapped

    return alignments, has_vlines


def extract_table_data_rows(rows: list[str], sep_re: re.Pattern[str]) -> list[list[str]]:
    """Extract non-separator data rows from Org pipe-table lines."""
    data_rows: list[list[str]] = []
    for line in rows:
        if sep_re.match(line):
            continue
        stripped = line.strip()
        if stripped.startswith("|"):
            stripped = stripped[1:]
        if stripped.endswith("|"):
            stripped = stripped[:-1]
        data_rows.append([cell.strip() for cell in stripped.split("|")])
    return data_rows


def table_rows_to_latex(data_rows: list[list[str]], attrs: dict[str, str]) -> str:
    """Convert Org table rows and #+ATTR_LaTeX math attributes to a LaTeX math expression."""
    env = attrs.get("environment", "").strip()
    align_raw = attrs.get("align", "").strip()
    if not env:
        env = "array" if align_raw else "matrix"

    body = " \\\\\n".join(" & ".join(row) for row in data_rows)
    math_args = attrs.get("math-arguments", "").strip()
    if env == "array" and not math_args:
        aligns, _ = parse_latex_table_align(align_raw)
        max_cols = max((len(row) for row in data_rows), default=0)
        if aligns:
            colspec = "".join({"left": "l", "center": "c", "right": "r"}[a] for a in aligns)
        else:
            colspec = "c" * max(max_cols, 1)
        math_args = f"{{{colspec}}}"

    inner = f"\\begin{{{env}}}{math_args}\n{body}\n\\end{{{env}}}"
    prefix = attrs.get("math-prefix", "").strip()
    suffix = attrs.get("math-suffix", "").strip()
    parts = [part for part in (prefix, inner, suffix) if part]
    return " ".join(parts)

