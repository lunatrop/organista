"""Tests for Org-mode embedded LaTeX parsing and native MathML rendering."""

from __future__ import annotations

import re

from organista.org_format import render_org_html
from organista.org_latex import latex_to_mathml
from organista.org_parser import parse_org

_MATH_BLOCK_RE = re.compile(r"<math\b[^>]*>.*?</math>", re.DOTALL)


def test_inline_math_core_constructs() -> None:
    org = (
        "* Math\n"
        r"Single var $x$, fraction \(\frac{a}{b}\), roots $\sqrt{x}$ and $\sqrt[3]{y}$, "
        r"scripts $x_i^2$ and $x^2_i$, prime $f'(x)$." "\n"
        r"Big ops $\sum_{i=1}^n i$, $\int_0^\infty e^{-x} dx$, $\lim_{x \to 0} \frac{\sin x}{x}$." "\n"
        r"Delims $\left( \frac{1}{2} \right)$ and $\left. \frac{dy}{dx} \right|_{x=0}$." "\n"
        r"Fonts $\mathbb{R}$, $\mathcal{L}$, $\mathbf{x}$, $\text{for all } x$." "\n"
        r"Accents $\hat{x}$, $\overline{AB}$, $\underbrace{a+b}_{n}$, $\boxed{E=mc^2}$." "\n"
        r"Infix ${a + b \over c}$ and ${n \choose k}$." "\n"
    )
    html = render_org_html(parse_org(org)).html

    assert "<mi>x</mi>" in html
    assert "<mfrac><mi>a</mi><mi>b</mi></mfrac>" in html
    assert "<msqrt><mi>x</mi></msqrt>" in html
    assert "<mroot><mi>y</mi><mn>3</mn></mroot>" in html
    assert "<msubsup><mi>x</mi><mi>i</mi><mn>2</mn></msubsup>" in html
    assert "<msubsup><mi>x</mi><mi>i</mi><mn>2</mn></msubsup>" in html
    assert "′" in html
    assert "∑" in html
    assert "∫" in html
    assert "∞" in html
    assert "→" in html
    assert "sin" in html
    assert 'stretchy="true"' in html
    assert "ℝ" in html
    assert "ℒ" in html
    assert "𝐱" in html
    assert "<mtext>for all\u00a0</mtext>" in html
    assert "<mover accent=\"true\"><mi>x</mi><mo>^</mo></mover>" in html
    assert "¯" in html
    assert "⏟" in html
    assert 'class="org-math-boxed"' in html
    assert '<mfrac linethickness="0">' in html


def test_currency_code_url_and_emphasis_safety() -> None:
    org = (
        "* Safety\n"
        r"Costs $100 and $200, range $50-$100, escaped \$25, \dollar and \USD." "\n"
        r"Code ~$PATH and $1~ and verbatim =$a + $b= stay literal." "\n"
        r"Math with emphasis chars $x_1 + x_2 = a * b / c$ stays intact." "\n"
        r"URL https://example.com/$a_b$ stays a link." "\n"
    )
    html = render_org_html(parse_org(org)).html

    # Only the genuine math expression $x_1 + x_2 = a * b / c$ should emit <math>.
    math_spans = _MATH_BLOCK_RE.findall(html)
    assert len(math_spans) == 1
    assert "<msub><mi>x</mi><mn>1</mn></msub>" in math_spans[0]
    assert "<u>" not in html
    assert "<del>" not in html
    assert "<strong>" not in html
    assert "<em>" not in html
    assert "$100" in html
    assert "$200" in html
    assert "$50-$100" in html
    assert 'escaped <span class="org-entity">$</span>25' in html
    assert '<span class="org-entity">$</span> and <span class="org-entity">$</span>' in html
    assert '<code class="org-inline-code">$PATH and $1</code>' in html
    assert '<code class="org-verbatim">$a + $b</code>' in html
    assert 'href="https://example.com/$a_b$"' in html


def test_display_math_and_latex_environments() -> None:
    org = (
        "* Equations\n"
        "\\[\n"
        r"\sum_{k=1}^{n} k = \frac{n(n+1)}{2}" "\n"
        "\\]\n"
        "$$\n"
        r"\prod_{i=1}^{m} x_i" "\n"
        "$$\n"
        r"\begin{equation}" "\n"
        r"  % comment should be stripped" "\n"
        r"  A = \begin{pmatrix} 1 & 2 \\ 3 & 4 \end{pmatrix}" "\n"
        r"\end{equation}" "\n"
        r"\begin{equation}" "\n"
        r"  f(x) = \begin{cases} x & \text{if $x > 0$} \\ 0 & \text{otherwise} \end{cases}" "\n"
        r"\end{equation}" "\n"
        r"\begin{equation*}" "\n"
        r"  y = mx + b" "\n"
        r"\end{equation*}" "\n"
        r"\begin{align}" "\n"
        r"  a &= b + c \tag{*} \\" "\n"
        r"  d &= e \nonumber" "\n"
        r"\end{align}" "\n"
        "#+BEGIN_EXPORT latex\n"
        r"\begin{equation}" "\n"
        r"  * not a heading" "\n"
        r"  z = 1" "\n"
        r"\end{equation}" "\n"
        "#+END_EXPORT\n"
        "#+BEGIN_SRC latex\n"
        r"\frac{1}{2}" "\n"
        "#+END_SRC\n"
        r"\begin{tikzpicture}" "\n"
        r"\draw (0,0) -- (1,1);" "\n"
        r"\end{tikzpicture}" "\n"
    )
    doc = parse_org(org)
    # '* not a heading' inside #+BEGIN_EXPORT latex must not create a new heading
    assert [h.title for h in doc.headings] == ["Equations"]

    html = render_org_html(doc).html
    assert 'display="block"' in html
    assert "<munderover><mo largeop=\"true\">∑</mo>" in html
    assert "<munderover><mo largeop=\"true\">∏</mo>" in html
    assert "comment should be stripped" not in html
    assert 'class="org-math-matrix"' in html
    assert 'class="org-math-cases"' in html
    assert "<mtext>if\u00a0</mtext>" in html
    assert 'class="org-math-align"' in html
    assert '<span class="org-eq-tag">(1)</span>' in html
    assert '<span class="org-eq-tag">(2)</span>' in html
    assert '<span class="org-eq-tag">(*)</span>' in html
    assert '<span class="org-eq-tag">(3)</span>' in html
    assert '<span class="org-eq-tag">(4)</span>' not in html
    # #+BEGIN_SRC latex stays a code card
    assert '<div class="org-code-lang">latex</div>' in html
    assert '<pre class="org-code"><code>\\frac{1}{2}</code></pre>' in html
    # Non-math env falls back to code card
    assert '<div class="org-code-lang">latex (tikzpicture)</div>' in html


def test_options_tex_nil_and_verbatim() -> None:
    off_doc = parse_org("#+OPTIONS: tex:nil\n* H\nValue $x^2$.\n")
    off_html = render_org_html(off_doc).html
    assert "<math" not in off_html
    assert "$x^2$" in off_html

    verb_doc = parse_org("#+OPTIONS: tex:verbatim\n* H\nValue $x^2$.\n\\[\na+b\n\\]\n")
    verb_html = render_org_html(verb_doc).html
    assert "<math" not in verb_html
    assert '<code class="org-math-verbatim">x^2</code>' in verb_html
    assert '<pre class="org-code org-math-verbatim"><code>a+b</code></pre>' in verb_html


def test_org_prose_entities_and_paths() -> None:
    org = r"* Notes" "\n" r"Greek \alpha, arrow \Rightarrow, limit \infty, rel \le, path C:\Users\notes." "\n"
    html = render_org_html(parse_org(org)).html
    assert '<span class="org-entity">α</span>' in html
    assert '<span class="org-entity">⇒</span>' in html
    assert '<span class="org-entity">∞</span>' in html
    assert '<span class="org-entity">≤</span>' in html
    assert r"C:\Users\notes." in html


def test_search_highlights_math_container_without_corrupting_mathml() -> None:
    org = (
        "* Folded Section\n"
        r"The parameter $\alpha + \frac{1}{2}$ appears here." "\n"
        ":PROPERTIES:\n"
        r":Formula: $\beta + \gamma$" "\n"
        ":END:\n"
    )
    doc = parse_org(org)

    res = render_org_html(doc, search_query="alpha", fold_all=True)
    assert res.match_count == 1
    assert '<details class="org-node level-1 org-node-matched" open>' in res.html
    assert '<mark id="org-hit-0" class="org-hit org-hit-active" data-hit="0"><span class="org-math">' in res.html
    for math_el in _MATH_BLOCK_RE.findall(res.html):
        assert "<mark" not in math_el

    # Matching LaTeX command name ('frac') also highlights outer math span
    res_frac = render_org_html(doc, search_query="frac")
    assert res_frac.match_count == 1
    for math_el in _MATH_BLOCK_RE.findall(res_frac.html):
        assert "<mark" not in math_el

    # Matching formula inside folded :PROPERTIES: drawer auto-opens drawer
    res_prop = render_org_html(doc, search_query="beta", fold_all=True)
    assert res_prop.match_count == 1
    assert '<details class="org-drawer" open><summary class="org-drawer-title">:PROPERTIES:</summary>' in res_prop.html


def test_latex_compiler_handles_unbalanced_and_unknown_gracefully() -> None:
    math_html, tag, _plain = latex_to_mathml(r"\frac{a + \unknowncmd{b", display=False)
    assert "<math" in math_html
    assert tag is None
    assert r"\unknowncmd" in math_html


def test_multiline_inline_paren_math_and_table_math() -> None:
    org = (
        "* Multi\n"
        r"Inline \(a +" "\n"
        r"b = c\) continues." "\n"
        "| Expr | Value |\n"
        "|------+-------|\n"
        r"| $x^2$ | 4 |" "\n"
    )
    html = render_org_html(parse_org(org)).html
    assert len(_MATH_BLOCK_RE.findall(html)) == 2
    assert "<msup><mi>x</mi><mn>2</mn></msup>" in html


def test_attr_latex_math_matrices_and_chained_multiplication() -> None:
    org = (
        "* Matrices\n"
        "#+ATTR_LaTeX: :mode math :environment bmatrix :math-suffix \\times\n"
        "| 1 | 2 |\n"
        "| 3 | 4 |\n"
        "#+ATTR_LATEX: :mode math :environment bmatrix\n"
        "| 5 | 6 |\n"
        "| 7 | 8 |\n"
        "\n"
        "Inline matrix:\n"
        "#+attr_latex: :mode inline-math :environment pmatrix\n"
        "| a | b |\n"
        "| c | d |\n"
        "\n"
        "Array env:\n"
        "#+ATTR_LaTeX: :mode math :environment array :align |l|c|r|\n"
        "| x | y | z |\n"
    )
    html = render_org_html(parse_org(org)).html

    assert "ATTR_LaTeX" not in html
    assert "ATTR_LATEX" not in html
    assert "attr_latex" not in html

    # Chained bmatrix tables share a single display math block with multiplication sign
    math_blocks = re.findall(r'<div class="org-math-block">.*?</div>\s*</div>', html, re.DOTALL)
    assert len(math_blocks) == 2
    chained = math_blocks[0]
    assert chained.count('class="org-math-matrix"') == 2
    assert "×" in chained
    assert "<mn>1</mn>" in chained and "<mn>8</mn>" in chained

    # Inline pmatrix renders as inline math span
    assert 'class="org-math"' in html
    assert "<mi>a</mi>" in html and "<mi>d</mi>" in html

    # Array env renders as math block
    array_block = math_blocks[1]
    assert "<mi>x</mi>" in array_block and "<mi>y</mi>" in array_block and "<mi>z</mi>" in array_block


def test_attr_latex_regular_table_align_booktabs_width_and_caption() -> None:
    org = (
        "* Tables\n"
        "#+CAPTION: Results for $\\alpha$\n"
        "#+ATTR_LaTeX: :align lcr :booktabs t :width 0.8\\textwidth :center nil\n"
        "| Left | Center | Right |\n"
        "|------+--------+-------|\n"
        "| a | b | c |\n"
    )
    html = render_org_html(parse_org(org)).html

    assert "ATTR_LaTeX" not in html
    assert "#+CAPTION" not in html
    assert "org-table-booktabs" in html
    assert "width:80%" in html
    assert "margin-left:0" in html
    assert "text-align:left" in html
    assert "text-align:center" in html
    assert "text-align:right" in html
    assert "<caption>" in html
    assert "<mi>α</mi>" in html


def test_attr_latex_special_theorem_and_proof_blocks_with_nested_math() -> None:
    org = (
        "* Theorems\n"
        "#+ATTR_LaTeX: :options [Euler's Identity $e^{i\\pi}+1=0$]\n"
        "#+BEGIN_theorem\n"
        "A fundamental relation.\n"
        "#+END_theorem\n"
        "\n"
        "#+ATTR_LaTeX: :options [Proof of Theorem 1]\n"
        "#+BEGIN_proof\n"
        "Consider:\n"
        "\\[\n"
        "e^{i\\theta} = \\cos\\theta + i\\sin\\theta\n"
        "\\]\n"
        "#+END_proof\n"
    )
    html = render_org_html(parse_org(org)).html

    assert "ATTR_LaTeX" not in html
    assert '<div class="org-theorem">' in html
    assert "Euler" in html and "<mi>π</mi>" in html
    assert '<div class="org-proof">' in html
    assert '<div class="org-proof-title">Proof of Theorem 1</div>' in html
    assert 'display="block"' in html
    assert '<div class="org-proof-qed">∎</div>' in html


def test_attr_latex_lists_hr_preamble_orphan_and_search() -> None:
    org = (
        "#+ATTR_LaTeX: :mode math :environment bmatrix\n"
        "| 9 | 0 |\n"
        "| 0 | 9 |\n"
        "\n"
        "* Details\n"
        "#+attr_latex: :environment itemize*\n"
        "#+attr_latex: :options [label=(\\alph*)]\n"
        "- first\n"
        "- second\n"
        "\n"
        "#+ATTR_LaTeX: :width .6\\textwidth :thickness 0.8pt\n"
        "-----\n"
        "\n"
        "#+LATEX: \\newpage\n"
        "\n"
        "#+ATTR_LaTeX: :width 0.5\\textwidth\n"
        "\n"
        "Plain paragraph after blank line.\n"
    )
    doc = parse_org(org)
    res = render_org_html(doc)
    html = res.html

    assert "ATTR_LaTeX" not in html
    assert "attr_latex" not in html
    # Preamble matrix rendered
    assert "<mn>9</mn>" in html and 'class="org-math-matrix"' in html
    # Stacked list attrs
    assert "org-list-inline" in html
    assert "list-style-type:lower-alpha" in html
    # Horizontal rule styling and #+LATEX: \newpage
    assert 'class="org-hr"' in html
    assert "width:60%" in html
    assert "border-top-width:0.8pt" in html
    assert '<hr class="org-hr">' in html
    # Orphan #+ATTR_LaTeX before blank line does not wrap later paragraph
    assert '<div class="org-text">Plain paragraph after blank line.</div>' in html
    assert "width:50%" not in html

    # Search matches inside :mode math matrix and :options [...]
    res_matrix = render_org_html(doc, search_query="9")
    assert res_matrix.match_count >= 1
    assert '<mark id="org-hit-0"' in res_matrix.html

    opt_doc = parse_org(
        "* Search Opt\n"
        "#+ATTR_LaTeX: :options [Special Lemma]\n"
        "#+BEGIN_theorem\n"
        "Body text.\n"
        "#+END_theorem\n"
    )
    res_opt = render_org_html(opt_doc, search_query='"Special Lemma"')
    assert res_opt.match_count == 1
    assert '<mark id="org-hit-0"' in res_opt.html


def test_no_embedded_null_characters_in_rendered_html() -> None:
    org = (
        "* Null\x00Safety\n"
        r"Inline math $x + y = 0$ and $\alpha$." "\n"
        "Code with link ~see [[https://example.com][here]]~ and =verbatim [[https://a.com][b]]=.\n"
        "#+BEGIN_SRC python\n"
        "x = 'a\x00b'\n"
        "#+END_SRC\n"
    )
    doc = parse_org(org)
    for query in ("", "0", "org", "math", "orgmath", "alpha", "example"):
        res = render_org_html(doc, filename="bad\x00name.org", search_query=query)
        assert "\x00" not in res.html
        assert "\ue000" not in res.html
        assert "\ue001" not in res.html
        assert "\ue002" not in res.html
        assert "\ue003" not in res.html


def test_org_pretty_entities_comprehensive() -> None:
    org = (
        "#+TITLE: \\alpha{}Notes \\mdash \\LaTeX\n"
        "* \\rarr Heading with \\checkmark\n"
        "Arrows: \\rarr \\larr \\harr \\rArr \\lArr \\hArr \\crarr\n"
        "Quotes & dashes: \\ldquo{}Hello\\rdquo \\lsquo{}world\\rsquo \\mdash \\ndash \\hellip \\laquo\\raquo\n"
        "Symbols: \\bull \\middot \\checkmark \\cross \\spades \\hearts \\clubs \\diams \\S \\P \\dag \\ddag\n"
        "Fractions & sups: \\frac12 \\frac14 \\frac34 \\sup1 \\sup2 \\sup3 \\there4 \\deg\n"
        "Accents: \\eacute \\uuml \\ntilde \\ccedil \\szlig \\AA \\O \\AE \\OE\n"
        "Terminated: \\alpha{}bar and \\copy{}2026\n"
    )
    html = render_org_html(parse_org(org)).html
    assert "αNotes — LaTeX" in html or ('<span class="org-entity">α</span>Notes' in html)
    for expected in (
        "→", "←", "↔", "⇒", "⇐", "⇔", "↵",
        "“", "”", "‘", "’", "—", "–", "…", "«", "»",
        "•", "·", "✓", "✗", "♠", "♥", "♣", "♦", "§", "¶", "†", "‡",
        "½", "¼", "¾", "¹", "²", "³", "∴", "°",
        "é", "ü", "ñ", "ç", "ß", "Å", "Ø", "Æ", "Œ", "©",
    ):
        assert expected in html
    assert '<span class="org-entity">α</span>bar' in html
    assert '<span class="org-entity">©</span>2026' in html



