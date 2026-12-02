from lxml import etree
import pytest

from backend.app.services import mathfmt as fmt


def test_latex_dialects_and_xml_roundtrip():
    expr = "\n" + r"\Biggl( A \sqcup B \Biggr) − \text{效率 20% 与 5\%}" + "\n + x "
    clean = fmt.sanitize_latex(expr)
    assert clean == r"\left( A \sqcup B \right) - \text{效率 20\% 与 5\%} + x"
    assert fmt.sanitize_latex(clean) == clean
    xml = fmt.latex_for_lark_xml(expr + r" & j < t > r + \operatorname{MoLT} \tfrac ab \dfrac cd")
    assert "&amp;" in xml and "&lt;" in xml and "&gt;" in xml
    latex = etree.fromstring(f"<latex>{xml}</latex>").text
    assert r"A \cup B" in latex and r"\mathrm{MoLT} \frac ab \frac cd" in latex


def test_inline_math_code_and_currency():
    source = r"花 $5 或 $10.50；$ x + 1 $，\( z^r \)。`$ x $` 和 ``\( x \) ` y``。"
    expected = r"花 $5 或 $10.50；$x + 1$，$z^r$。`$ x $` 和 ``\( x \) ` y``。"
    assert fmt.normalize_markdown_math(source) == expected
    assert fmt.normalize_markdown_math(r"价格 \$20 与 $7.50，结果 $x$") == r"价格 \$20 与 $7.50，结果 $x$"


@pytest.mark.parametrize("fence", [("```python", "```"), ("~~~~", "~~~~~")])
def test_fences_and_multiline_code_spans_are_opaque(fence):
    start, end = fence
    code = start + "\n  $$ x $$\n**$ a $** \\( b \\)\n" + end
    source = "先\n" + code + "\n再 ``a\n$ x $`b`` 与 $ y $"
    assert fmt.normalize_markdown_math(source) == source[:-5] + "$y$"


@pytest.mark.parametrize("delimited", [r"\[ j < t \]", "$$ j < t $$", "$$\n    j < t\n    $$"])
def test_display_is_unindented_and_idempotent(delimited):
    source = "- 条件\n    " + delimited + "\n- 结论"
    expected = "- 条件\n\n$$\nj < t\n$$\n\n- 结论"
    assert fmt.normalize_markdown_math(source) == expected
    assert fmt.normalize_markdown_math(expected) == expected


@pytest.mark.parametrize("source,expected", [
    (r"**$2.0\times$**", r"$2.0\times$"),
    (r"**$1.7\times$ token 效率**", r"$1.7\times$ **token 效率**"),
    ("**$0.012$ 至 $1.039$**", "$0.012$ **至** $1.039$"),
    ("**严格前缀（$ j < t $）**", "**严格前缀**（$j < t$）"),
    ("**正常加粗**", "**正常加粗**"),
])
def test_molt_bold_math_boundaries(source, expected):
    assert fmt.normalize_markdown_math(source) == expected


@pytest.mark.parametrize("expr,expected", [
    (r"\frac{\mathrm{L}_E}{z^r}", "L_E/zʳ"),
    (r"\text{效率} \times 2 \pm \alpha", "效率 × 2 ± α"),
    (r"\mathbf{A} \sqcup \mathcal{B} \to \Omega", "A ∪ B → Ω"),
    (r"x_2^n \geq y^{10}", "x₂ⁿ ≥ y¹⁰"),
    (r"\ell \in S \subseteq T \cap U", "ℓ ∈ S ⊆ T ∩ U"),
])
def test_unicode_fallback(expr, expected):
    assert fmt.latex_to_unicode(expr) == expected


@pytest.mark.parametrize("display", [False, True])
def test_omml_native_fraction(display):
    ns = {"m": "http://schemas.openxmlformats.org/officeDocument/2006/math"}
    expr = r"\frac{z^r}{1 + \alpha}"
    element = fmt.latex_to_omml_element(expr, display=display)
    assert etree.QName(element).localname == ("oMathPara" if display else "oMath")
    assert element.xpath(".//m:f/m:num", namespaces=ns)
    assert etree.fromstring(fmt.latex_to_omml_xml(expr, display=display)).tag == element.tag


def test_conversion_error_returns_none(monkeypatch):
    import latex2mathml.converter

    def fail(*args, **kwargs):
        raise ValueError("bad LaTeX")
    monkeypatch.setattr(latex2mathml.converter, "convert", fail)
    assert fmt.latex_to_omml_xml("x") is None
    assert fmt.latex_to_omml_element("x") is None


@pytest.mark.parametrize("source, expected", [
    (r"**$1.7\times$ token 效率**", r"$1.7\times$ **token 效率**"),
    (r"**$2.0\times$**", r"$2.0\times$"),
    (r"**$-0.012$ 至 $+0.039$**", r"$-0.012$ **至** $+0.039$"),
    ("1. $$x$$", "\n\n$$\nx\n$$\n\n"),
    ("- item\n    $$x$$\n  - sub", "- item\n\n$$\nx\n$$\n\n  - sub"),
    ("- ~~~\n  $ x $\n  ~~~\n$ y $", "- ~~~\n  $ x $\n  ~~~\n$y$"),
    ("价格 $5 $ x $", "价格 $5 $x$"),
])
def test_damaged_math_and_list_boundaries(source, expected):
    assert fmt.normalize_markdown_math(source) == expected
    assert fmt.normalize_markdown_math(expected) == expected


def test_all_requested_unicode_operators_and_letters():
    commands = r"\times \cdot \pm \le \leq \ge \geq \ne \neq \approx \to \rightarrow \leftarrow \leftrightarrow \in \notin \subset \subseteq \cup \sqcup \cap \infty \sum \prod \ell"
    assert fmt.latex_to_unicode(commands) == "× · ± ≤ ≤ ≥ ≥ ≠ ≠ ≈ → → ← ↔ ∈ ∉ ⊂ ⊆ ∪ ∪ ∩ ∞ ∑ ∏ ℓ"
    greek = "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi omicron pi rho sigma tau upsilon phi chi psi omega"
    uppercase = "Delta Sigma Omega Lambda Theta Phi Psi Pi Gamma"
    assert fmt.latex_to_unicode(" ".join("\\" + s for s in (greek + " " + uppercase).split())).replace(" ", "") in {
        "αβγδεζηθικλμνξοπρστυφχψωΔΣΩΛΘΦΨΠΓ", "αβγδϵζηθικλμνξοπρστυϕχψωΔΣΩΛΘΦΨΠΓ"}
