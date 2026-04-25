"""
Report Generation Pipeline.

Multi-step approach:
  Step 1: Generate research outline (Gemini)
  Step 2: For each section, retrieve relevant chunks
  Step 3: Generate section content grounded in evidence
  Step 4: Generate abstract and discussion/conclusion
  Step 5: Assemble into ReportContent
  Step 6: Export to PDF + JSON + evidence_map.json
"""
import json
import logging
import time
from dataclasses import asdict, dataclass, field

from app.core.config import get_settings
from app.core.exceptions import GenerationError
from app.pdf.generator import ReportContent, ReportSection
from app.pipelines.retrieval import RetrievalResult, run_retrieval_pipeline
from app.providers.base import EmbeddingProvider, LLMProvider
from app.vectorstore.base import VectorStore

logger = logging.getLogger(__name__)

# ── Prompt templates ────────────────────────────────────────────────────────

_SYSTEM_PROMPT = (
    "You are an expert academic researcher and science writer. "
    "You produce clear, rigorous, well-structured academic text. "
    "You only make claims that are directly supported by the provided evidence. "
    "If evidence is weak or insufficient, you explicitly state this. "
    "You never fabricate citations, statistics, or facts not present in the evidence."
)

_OUTLINE_PROMPT = """\
You are generating the outline for a research report on the following topic:

TOPIC: {topic}

Available source material summary:
{context_summary}

Generate a structured research report outline with {max_sections} main sections.
Do NOT include Abstract, Discussion, Conclusion, or References — those are added separately.

Output ONLY a JSON array of section titles, like:
["Background and Context", "Key Methods", "Main Findings", ...]

Respond ONLY with the JSON array. No preamble or explanation.
"""

_SECTION_PROMPT = """\
You are writing the "{section_title}" section of a research report on:

TOPIC: {topic}

Use ONLY the following retrieved evidence to write this section.
Do NOT hallucinate or introduce information not present in the evidence.
If the evidence is insufficient, state this explicitly.

--- RETRIEVED EVIDENCE ---
{evidence}
--- END EVIDENCE ---

Write a thorough, academically-styled section of 3–6 paragraphs.
Use precise language. Cite evidence implicitly (e.g., "the data shows...", "studies indicate...").
Do NOT use numbered references. Do NOT include a section heading in your response.
"""

_ABSTRACT_PROMPT = """\
Write an academic abstract (200–300 words) for a research report on:

TOPIC: {topic}

The report covers these sections: {section_titles}

Key findings from the report:
{key_findings}

Write a concise, informative abstract. Do NOT mention "this report" — write as a standalone abstract.
"""

_DISCUSSION_PROMPT = """\
Write the Discussion section for a research report on:

TOPIC: {topic}

Sections covered: {section_titles}

Key findings from the report:
{key_findings}

Synthesize the findings, discuss implications, limitations, and suggest future directions.
3–5 paragraphs. Academic style.
"""

_CONCLUSION_PROMPT = """\
Write a concise Conclusion (2–3 paragraphs) for a research report on:

TOPIC: {topic}

Summary of main findings:
{key_findings}

Restate the significance, summarize conclusions, and give a forward-looking statement.
Do NOT start with "In conclusion".
"""


# ── Evidence formatting ──────────────────────────────────────────────────────

def _format_evidence(chunks: list) -> str:
    """Format retrieved chunks as numbered evidence blocks."""
    parts = []
    for i, chunk in enumerate(chunks, 1):
        header = f"[{i}] Source: {chunk.source_filename}, Page {chunk.page_number}"
        if chunk.section_heading:
            header += f", Section: {chunk.section_heading}"
        parts.append(f"{header}\n{chunk.text}")
    return "\n\n".join(parts)


def _extract_key_findings(sections: list[ReportSection]) -> str:
    """Extract first paragraph of each section as a summary of key findings."""
    findings = []
    for sec in sections:
        first_para = sec.content.strip().split("\n\n")[0]
        findings.append(f"[{sec.title}]: {first_para[:300]}...")
    return "\n".join(findings)


def _context_summary(retrieval: RetrievalResult) -> str:
    """Summarize retrieved context for outline generation."""
    doc_names = list({c.source_filename for c in retrieval.chunks})
    headings = list({c.section_heading for c in retrieval.chunks if c.section_heading})
    return (
        f"Sources: {', '.join(doc_names[:5])}\n"
        f"Key topics found: {', '.join(headings[:10])}\n"
        f"Total retrieved chunks: {len(retrieval.chunks)}"
    )


# ── Evidence map ─────────────────────────────────────────────────────────────

@dataclass
class EvidenceMapEntry:
    chunk_id: str
    doc_id: str
    source_filename: str
    page_number: int
    section_heading: str | None
    text_snippet: str  # first 200 chars


@dataclass
class EvidenceMap:
    report_id: str
    topic: str
    sections: dict[str, list[EvidenceMapEntry]] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "report_id": self.report_id,
            "topic": self.topic,
            "sections": {
                k: [asdict(e) for e in v]
                for k, v in self.sections.items()
            },
            "total_chunks_used": sum(len(v) for v in self.sections.values()),
        }


# ── Main pipeline ─────────────────────────────────────────────────────────────

async def run_generation_pipeline(
    report_id: str,
    project_id: str,
    topic: str,
    title: str | None,
    llm: LLMProvider,
    embedding_provider: EmbeddingProvider,
    vector_store: VectorStore,
) -> tuple[ReportContent, EvidenceMap]:
    """
    Execute the full report generation pipeline.
    Returns (ReportContent, EvidenceMap).
    """
    settings = get_settings()
    start_time = time.monotonic()
    evidence_map = EvidenceMap(report_id=report_id, topic=topic)

    # ── Step 1: Initial retrieval for outline generation ────────────────────
    logger.info("generation_step1_outline_retrieval", extra={"project_id": project_id})
    initial_retrieval = await run_retrieval_pipeline(
        query=topic,
        project_id=project_id,
        embedding_provider=embedding_provider,
        vector_store=vector_store,
        top_k=settings.default_top_k,
    )

    if not initial_retrieval.chunks:
        raise GenerationError(
            "No relevant content found in vector store. "
            "Please ensure documents are ingested before generating a report.",
            detail=f"project_id={project_id}",
        )

    # ── Step 2: Generate outline ─────────────────────────────────────────────
    logger.info("generation_step2_outline", extra={"project_id": project_id})
    outline_prompt = _OUTLINE_PROMPT.format(
        topic=topic,
        context_summary=_context_summary(initial_retrieval),
        max_sections=settings.max_sections,
    )
    outline_result = await llm.generate(
        prompt=outline_prompt,
        system_prompt=_SYSTEM_PROMPT,
        temperature=0.3,
    )

    section_titles = _parse_outline(outline_result.text)
    logger.info(
        "generation_outline_parsed",
        extra={"sections": section_titles},
    )

    # ── Step 3 & 4: Per-section retrieval + generation ────────────────────────
    sections: list[ReportSection] = []

    for sec_title in section_titles:
        logger.info("generation_section", extra={"section": sec_title})

        # Retrieve section-specific evidence
        retrieval = await run_retrieval_pipeline(
            query=f"{topic} — {sec_title}",
            project_id=project_id,
            embedding_provider=embedding_provider,
            vector_store=vector_store,
            top_k=settings.default_top_k,
        )

        if not retrieval.chunks:
            logger.warning(
                "generation_section_no_evidence",
                extra={"section": sec_title},
            )
            content = (
                f"Insufficient evidence was found in the source documents to fully address "
                f"'{sec_title}'. This section requires additional source material."
            )
            sections.append(ReportSection(title=sec_title, content=content, chunk_ids=[]))
            continue

        # Build evidence map entry
        evidence_map.sections[sec_title] = [
            EvidenceMapEntry(
                chunk_id=c.chunk_id,
                doc_id=c.doc_id,
                source_filename=c.source_filename,
                page_number=c.page_number,
                section_heading=c.section_heading,
                text_snippet=c.text[:200],
            )
            for c in retrieval.chunks
        ]

        # Generate section content
        section_prompt = _SECTION_PROMPT.format(
            section_title=sec_title,
            topic=topic,
            evidence=_format_evidence(retrieval.chunks),
        )
        section_result = await llm.generate(
            prompt=section_prompt,
            system_prompt=_SYSTEM_PROMPT,
            temperature=settings.generation_temperature,
            max_tokens=settings.max_tokens_per_section,
        )

        sections.append(
            ReportSection(
                title=sec_title,
                content=section_result.text,
                chunk_ids=[c.chunk_id for c in retrieval.chunks],
            )
        )

    # ── Step 5: Generate abstract, discussion, conclusion ────────────────────
    key_findings = _extract_key_findings(sections)
    section_titles_str = ", ".join(s.title for s in sections)

    logger.info("generation_step5_abstract", extra={"report_id": report_id})
    abstract_result = await llm.generate(
        prompt=_ABSTRACT_PROMPT.format(
            topic=topic,
            section_titles=section_titles_str,
            key_findings=key_findings,
        ),
        system_prompt=_SYSTEM_PROMPT,
        temperature=0.3,
    )

    logger.info("generation_step5_discussion", extra={"report_id": report_id})
    discussion_result = await llm.generate(
        prompt=_DISCUSSION_PROMPT.format(
            topic=topic,
            section_titles=section_titles_str,
            key_findings=key_findings,
        ),
        system_prompt=_SYSTEM_PROMPT,
        temperature=settings.generation_temperature,
    )

    logger.info("generation_step5_conclusion", extra={"report_id": report_id})
    conclusion_result = await llm.generate(
        prompt=_CONCLUSION_PROMPT.format(
            topic=topic,
            key_findings=key_findings,
        ),
        system_prompt=_SYSTEM_PROMPT,
        temperature=settings.generation_temperature,
    )

    # ── Step 6: Assemble report ───────────────────────────────────────────────
    report_title = title or f"Research Report: {topic}"

    report_content = ReportContent(
        title=report_title,
        topic=topic,
        abstract=abstract_result.text,
        sections=sections,
        discussion=discussion_result.text,
        conclusion=conclusion_result.text,
        report_id=report_id,
    )

    elapsed = time.monotonic() - start_time
    logger.info(
        "generation_complete",
        extra={
            "report_id": report_id,
            "sections": len(sections),
            "elapsed_s": round(elapsed, 2),
        },
    )

    return report_content, evidence_map


def _parse_outline(raw: str) -> list[str]:
    """
    Parse LLM output into a list of section titles.
    Handles JSON array or line-by-line fallback.
    """
    raw = raw.strip()

    # Remove markdown code fences if present
    if raw.startswith("```"):
        lines = raw.split("\n")
        raw = "\n".join(lines[1:-1]) if len(lines) > 2 else raw

    try:
        data = json.loads(raw)
        if isinstance(data, list):
            return [str(s).strip() for s in data if str(s).strip()]
    except (json.JSONDecodeError, ValueError):
        pass

    # Fallback: parse line by line, strip numbering
    import re
    titles = []
    for line in raw.split("\n"):
        line = line.strip().strip('"').strip("'").strip(",")
        line = re.sub(r"^\d+[\.\)]\s*", "", line)
        if line and len(line) > 2:
            titles.append(line)
    return titles
