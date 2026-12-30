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
