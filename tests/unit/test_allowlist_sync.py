"""Unit tests for research allowed hosts configuration synchronization."""

from brain_research.config import load_settings


def test_research_allowed_hosts_includes_all_required_domains() -> None:
    settings = load_settings()
    allowed = set(settings.research_allowed_hosts)

    required_domains = [
        "quantpedia.com",
        "www.quantpedia.com",
        "bankofengland.co.uk",
        "www.bankofengland.co.uk",
        "federalreserve.gov",
        "www.federalreserve.gov",
        "ecb.europa.eu",
        "www.ecb.europa.eu",
        "eia.gov",
        "www.eia.gov",
        "arxiv.org",
        "export.arxiv.org",
        "sec.gov",
        "fred.stlouisfed.org",
    ]

    for domain in required_domains:
        assert domain in allowed, (
            f"Domain {domain} missing from research_allowed_hosts!"
        )
