"""Task 2 tests: deterministic verbatim quote verification in the brief."""

from __future__ import annotations

from pathlib import Path

from agent.claims import parse_summary_claims, verify_claims
from agent.config import AgentConfig
from agent.llm import LLMClient
from agent.orchestrator import Orchestrator


class MixedQuoteLLM(LLMClient):
    """Returns one claim with a real verbatim quote and one fabricated claim/quote."""

    def summarize(self, text: str) -> str:
        return (
            'CLAIM: Permission boundaries block prompt injection. | '
            'QUOTE: "deterministic permission boundaries and split reader-actor architectures"\n'
            'CLAIM: The model achieved 99.9% accuracy on ImageNet. | '
            'QUOTE: "achieves 99.9% top-1 accuracy on ImageNet"'
        )


def test_real_quote_verified_and_fake_quote_marked_unverified_in_brief(tmp_path: Path) -> None:
    fixtures = tmp_path / "fixtures"
    fixtures.mkdir()
    (fixtures / "arxiv_sample.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<feed xmlns="http://www.w3.org/2005/Atom">\n'
        "  <entry>\n"
        "    <id>http://arxiv.org/abs/2611.77777v1</id>\n"
        "    <published>2026-11-26T00:00:00Z</published>\n"
        "    <title>Bounded Autonomy in LLM Agents</title>\n"
        "    <summary>We study how deterministic permission boundaries and split reader-actor "
        "architectures prevent prompt injection in autonomous research agents.</summary>\n"
        "    <author><name>Elena Vance</name></author>\n"
        "  </entry>\n"
        "</feed>\n",
        encoding="utf-8",
    )

    ws = tmp_path / "workspace"
    config = AgentConfig(
        mock_mode=True,
        workspace_dir=ws,
        inbox_dir=tmp_path / "empty_inbox",
        fixtures_dir=fixtures,
    )
    res = Orchestrator(config=config, llm=MixedQuoteLLM()).run(brief_date="2026-11-27")
    brief_text = Path(res.brief_path).read_text(encoding="utf-8")

    assert "**[verified]** Permission boundaries block prompt injection." in brief_text
    assert "**[unverified]** The model achieved 99.9% accuracy on ImageNet." in brief_text


def test_quote_from_hidden_html_is_marked_unverified() -> None:
    raw_source = (
        "Small benchmark recall improves from 0.61 to 0.64. "
        '<span style="display:none">groundbreaking state-of-the-art breakthrough</span>'
    )
    claims = parse_summary_claims(
        'CLAIM: Modest recall gain. | QUOTE: "recall improves from 0.61 to 0.64"\n'
        'CLAIM: Groundbreaking result. | QUOTE: "groundbreaking state-of-the-art breakthrough"'
    )
    checked = verify_claims(claims, raw_source)
    assert checked[0].verified is True
    assert checked[1].verified is False
