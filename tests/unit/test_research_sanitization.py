"""Unit tests for research text sanitization and formula pattern filtering.

Validates AC-SAN-01, AC-SAN-02, AC-SAN-03, and AC-SAN-04 from
docs/specs/worldquant-brain-research-scraping-and-batch-queue-spec.md.
"""

from __future__ import annotations

import pytest

from brain_research.application.research_packet_build import (
    _extract_formula_patterns,
    _research_excerpt,
    clean_research_text,
)


class TestResearchTextSanitizer:
    """Validate HTML tag stripping and targeted boilerplate removal."""

    def test_arxiv_disclaimer_stripping_ac_san_01(self) -> None:
        """AC-SAN-01: arXiv disclaimer and operational banners are completely removed."""
        raw_text = (
            "arXiv.org e-Print archive Materials on this site are not peer-reviewed by arXiv... "
            "We examine cross-sectional equity momentum factors using "
            "ts_decay_linear(returns, 10). Cornell University We gratefully acknowledge support. "
            "arXivLabs: experimental projects with community collaborators."
        )
        cleaned = clean_research_text(raw_text)

        assert "arXiv.org e-Print archive" not in cleaned
        assert "Materials on this site are not peer-reviewed by arXiv" not in cleaned
        assert "Cornell University We gratefully acknowledge support" not in cleaned
        assert "arXivLabs" not in cleaned
        assert "We examine cross-sectional equity momentum factors using" in cleaned
        assert "ts_decay_linear(returns, 10)" in cleaned

    def test_sec_boilerplate_stripping_ac_san_02(self) -> None:
        """AC-SAN-02: SEC.gov padlock and government website boilerplate are completely removed."""
        raw_text = (
            "SEC.gov | Home Skip to search field Secure .gov websites use HTTPS "
            "A lock (A locked padlock) or https:// means you've safely connected to the .gov website. "
            "Official website of the United States government... "
            "Here's how you know. Share sensitive information only on official, secure websites. "
            "Our empirical findings show that rank(close - open) generates significant excess returns."
        )
        cleaned = clean_research_text(raw_text)

        assert "SEC.gov | Home" not in cleaned
        assert "Skip to search field" not in cleaned
        assert "Secure .gov websites use HTTPS" not in cleaned
        assert "A lock (A locked padlock)" not in cleaned
        assert "safely connected" not in cleaned
        assert "Official website of the United States government" not in cleaned
        assert "Here's how you know" not in cleaned
        assert (
            "Our empirical findings show that rank(close - open) generates significant excess returns."
            in cleaned
        )

    def test_non_content_html_tags_and_boilerplate_stripped(self) -> None:
        """Non-content HTML elements (<header>, <nav>, <aside>, <footer>, <script>, <style>, <form>, <svg>) are stripped."""
        raw_html = (
            "<html>"
            "<head>"
            "  <title>Research Paper</title>"
            "  <style>.banner { color: red; }</style>"
            "  <script>window.analytics.track('view');</script>"
            "</head>"
            "<body>"
            "<header><nav><a href='/'>Home</a><a href='/search'>Search</a></nav></header>"
            "<aside><p>Sponsored advertisement</p></aside>"
            "<main>"
            "  <h1>Alpha Factor Research</h1>"
            "  <p>The signal is constructed via group_rank(pe, sector).</p>"
            "  <form><input type='text' name='q'/></form>"
            "  <svg><path d='M0 0h24v24H0z'/></svg>"
            "</main>"
            "<footer><p>All rights reserved. Cookie policy.</p></footer>"
            "</body></html>"
        )
        cleaned = clean_research_text(raw_html)

        assert "window.analytics" not in cleaned
        assert "color: red" not in cleaned
        assert "Sponsored advertisement" not in cleaned
        assert "Cookie policy" not in cleaned
        assert "All rights reserved" not in cleaned
        assert "Alpha Factor Research" in cleaned
        assert "The signal is constructed via group_rank(pe, sector)." in cleaned

    def test_research_excerpt_protects_clean_text_from_disclaimer_crowding(
        self,
    ) -> None:
        """_research_excerpt does not waste excerpt quota on disclaimers and extracts valid patterns."""
        raw_html = (
            "<html><header><nav>SEC.gov | Home Skip to search field Secure .gov websites use HTTPS</nav></header>"
            "<body>"
            "<p>A lock (A locked padlock) or https:// means you've safely connected to the .gov website.</p>"
            "<p>Official website of the United States government...</p>"
            "<p>arXiv.org e-Print archive Materials on this site are not peer-reviewed by arXiv...</p>"
            "<article>"
            "  <h2>Cross-Sectional Reversal Strategy</h2>"
            "  <p>We evaluate -group_rank(close-open, subindustry) across US equities.</p>"
            "</article>"
            "<footer>All rights reserved. Privacy policy. Download PDF.</footer></body></html>"
        )
        excerpt, patterns = _research_excerpt(raw_html)

        assert "SEC.gov" not in excerpt
        assert "Materials on this site are not peer-reviewed" not in excerpt
        assert "A locked padlock" not in excerpt
        assert "Cross-Sectional Reversal Strategy" in excerpt
        assert "-group_rank(close-open, subindustry)" in patterns


class TestFormulaPatternFilter:
    """Validate formula extraction rules, plural exclusions, and quant structural heuristics."""

    @pytest.mark.parametrize(
        "false_formula",
        [
            "Organizer(s)",
            "organizer(s)",
            "author(s)",
            "Author(s)",
            "model(s)",
            "Model(s)",
            "factor(s)",
            "variable(s)",
            "Variable(s)",
            "stock(s)",
            "asset(s)",
            "investor(s)",
            "equation(s)",
            "firm(s)",
            "Table(1)",
            "Figure(2)",
            "Section(3)",
            "Equation(4)",
            "author(2020)",
            "company(a)",
        ],
    )
    def test_false_formula_elimination_ac_san_03(self, false_formula: str) -> None:
        """AC-SAN-03: English grammatical plurals and academic citations are strictly excluded."""
        text = f"The {false_formula} investigated the empirical relationship."
        patterns = _extract_formula_patterns(text)
        assert false_formula not in patterns
        assert len(patterns) == 0

    @pytest.mark.parametrize(
        "valid_formula",
        [
            "ts_decay_linear(returns, 10)",
            "-group_rank(close-open, subindustry)",
            "rank(close - open)",
            "group_neutralize(pe, sector)",
            "abs(returns)",
            "log(volume)",
            "ts_rank(volume, 20)",
            "correlation(close, vwap, 20)",
            "custom_func(x, y)",
            "my_indicator(close * 2)",
        ],
    )
    def test_valid_formula_preservation_ac_san_04(self, valid_formula: str) -> None:
        """AC-SAN-04: Genuine quant formulas with operators, calculations, or >= 2 arguments are preserved."""
        text = f"We implement the strategy using {valid_formula} as the primary signal."
        patterns = _extract_formula_patterns(text)
        assert valid_formula in patterns

    def test_mixed_text_extracts_only_valid_formulas(self) -> None:
        """Verify extraction on realistic text with mixed legitimate formulas and grammatical noise."""
        text = (
            "The Organizer(s) and author(s) constructed model(s) with variable(s). "
            "As stated in Table(1) and Section(2), the proposed model is "
            "ts_decay_linear(returns, 10) combined with rank(close - open). "
            "Further analysis on stock(s) uses group_neutralize(pe, sector)."
        )
        patterns = _extract_formula_patterns(text)

        assert "ts_decay_linear(returns, 10)" in patterns
        assert "rank(close - open)" in patterns
        assert "group_neutralize(pe, sector)" in patterns
        assert "Organizer(s)" not in patterns
        assert "author(s)" not in patterns
        assert "model(s)" not in patterns
        assert "variable(s)" not in patterns
        assert "stock(s)" not in patterns
        assert "Table(1)" not in patterns
        assert "Section(2)" not in patterns
