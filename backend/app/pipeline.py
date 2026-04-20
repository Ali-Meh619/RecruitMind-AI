from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import fitz


SECTION_PATTERNS: dict[str, list[re.Pattern[str]]] = {
    "contact": [re.compile(r"^(contact|profile|personal information)$", re.I)],
    "summary": [re.compile(r"^(summary|professional summary|objective|about me)$", re.I)],
    "experience": [re.compile(r"^(experience|work experience|employment|professional experience)$", re.I)],
    "education": [re.compile(r"^(education|academic background)$", re.I)],
    "skills": [re.compile(r"^(skills|technical skills|core competencies|competencies)$", re.I)],
    "projects": [re.compile(r"^(projects|selected projects)$", re.I)],
    "certifications": [re.compile(r"^(certifications|licenses)$", re.I)],
    "languages": [re.compile(r"^(languages)$", re.I)],
}


COMMON_SKILLS = {
    "python",
    "fastapi",
    "django",
    "flask",
    "react",
    "typescript",
    "javascript",
    "node.js",
    "node",
    "sql",
    "postgresql",
    "mysql",
    "sqlite",
    "aws",
    "azure",
    "gcp",
    "docker",
    "kubernetes",
    "k8s",
    "terraform",
    "git",
    "graphql",
    "rest",
    "redis",
    "celery",
    "pandas",
    "numpy",
    "scikit-learn",
    "machine learning",
    "ml",
    "llm",
    "openai",
    "langchain",
    "rag",
    "ci/cd",
    "jenkins",
    "github actions",
    "linux",
    "java",
    "c++",
    "go",
    "rust",
    "leadership",
    "mentoring",
    "data analysis",
    "airflow",
}

SKILL_ALIASES = {
    "js": "javascript",
    "ts": "typescript",
    "k8s": "kubernetes",
    "postgres": "postgresql",
    "postgresql": "postgresql",
    "amazon web services": "aws",
    "machine learning": "ml",
    "large language models": "llm",
    "node": "node.js",
    "nodejs": "node.js",
    "ci/cd": "ci/cd",
}


@dataclass(slots=True)
class ResumeChunkPayload:
    section: str
    page_number: int | None
    chunk_index: int
    chunk_kind: str
    token_count: int
    text: str
    metadata_json: dict[str, Any]


@dataclass(slots=True)
class ParsedResumePayload:
    raw_text: str
    sections: dict[str, str]
    chunks: list[ResumeChunkPayload]
    thumbnail_path: str | None
    structured_profile: dict[str, Any]


def compute_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def approximate_token_count(text: str) -> int:
    return max(1, int(len(text.split()) * 1.2))


def normalize_skill(skill: str) -> str:
    normalized = re.sub(r"[^a-z0-9+/#.\- ]+", "", skill.lower()).strip()
    return SKILL_ALIASES.get(normalized, normalized)


def extract_text_from_pdf(pdf_path: Path) -> tuple[str, list[dict[str, Any]]]:
    doc = fitz.open(pdf_path)
    pages: list[dict[str, Any]] = []
    page_texts: list[str] = []

    for index, page in enumerate(doc):
        blocks = page.get_text("blocks")
        blocks = sorted(blocks, key=lambda item: (round(item[1], 1), round(item[0], 1)))
        page_text = "\n".join(block[4].strip() for block in blocks if len(block) > 4 and block[4].strip())
        pages.append({"page_number": index + 1, "text": page_text})
        if page_text:
            page_texts.append(page_text)

    doc.close()
    return "\n\n".join(page_texts).strip(), pages


def create_thumbnail(pdf_path: Path, output_path: Path) -> str | None:
    try:
        doc = fitz.open(pdf_path)
        page = doc.load_page(0)
        pix = page.get_pixmap(matrix=fitz.Matrix(1.6, 1.6), alpha=False)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        pix.save(output_path.as_posix())
        doc.close()
        return output_path.as_posix()
    except Exception:
        return None


def detect_sections(raw_text: str) -> dict[str, str]:
    sections: dict[str, list[str]] = {"general": []}
    current_section = "general"

    for raw_line in raw_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        matched_section = None
        for name, patterns in SECTION_PATTERNS.items():
            if any(pattern.match(line.rstrip(":")) for pattern in patterns):
                matched_section = name
                break

        if matched_section:
            current_section = matched_section
            sections.setdefault(current_section, [])
            continue

        sections.setdefault(current_section, []).append(line)

    materialized = {name: "\n".join(lines).strip() for name, lines in sections.items() if any(lines)}

    if "summary" not in materialized:
        lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
        materialized["summary"] = "\n".join(lines[:6]).strip()
    if "skills" not in materialized:
        inferred = ", ".join(sorted(extract_skills_from_text(raw_text)))
        if inferred:
            materialized["skills"] = inferred

    return materialized


def chunk_text(text: str, *, window_words: int = 140, overlap_words: int = 30) -> list[str]:
    words = text.split()
    if len(words) <= window_words:
        return [text.strip()] if text.strip() else []

    chunks: list[str] = []
    start = 0
    while start < len(words):
        end = min(len(words), start + window_words)
        chunk = " ".join(words[start:end]).strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(words):
            break
        start = max(end - overlap_words, start + 1)
    return chunks


def build_chunks(
    sections: dict[str, str],
    pages: list[dict[str, Any]],
    profile: dict[str, Any],
) -> list[ResumeChunkPayload]:
    chunks: list[ResumeChunkPayload] = []
    chunk_index = 0
    name = profile.get("name")
    years = profile.get("years_experience", 0)
    top_skills = profile.get("skills", [])[:8]

    for section_name, text in sections.items():
        if not text:
            continue
        section_chunks = chunk_text(text, window_words=180, overlap_words=40)
        if not section_chunks:
            section_chunks = [text]
        for idx, section_chunk in enumerate(section_chunks):
            chunk_kind = "section" if idx == 0 else "sliding_window"
            page_number = infer_page_number(section_chunk, pages)
            payload = ResumeChunkPayload(
                section=section_name,
                page_number=page_number,
                chunk_index=chunk_index,
                chunk_kind=chunk_kind,
                token_count=approximate_token_count(section_chunk),
                text=section_chunk,
                metadata_json={
                    "section": section_name,
                    "page_number": page_number,
                    "chunk_kind": chunk_kind,
                    "candidate_name": name,
                    "years_experience": years,
                    "top_skills": top_skills,
                },
            )
            chunks.append(payload)
            chunk_index += 1
    return chunks


def infer_page_number(chunk_text_value: str, pages: list[dict[str, Any]]) -> int | None:
    for page in pages:
        if chunk_text_value[:80] and chunk_text_value[:80] in page["text"]:
            return int(page["page_number"])
    return None


def extract_email(text: str) -> str | None:
    match = re.search(r"([A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,})", text, re.I)
    return match.group(1) if match else None


def extract_phone(text: str) -> str | None:
    match = re.search(r"(\+?\d[\d\-\s().]{7,}\d)", text)
    return match.group(1) if match else None


def infer_name(text: str) -> str | None:
    for line in text.splitlines():
        clean = line.strip()
        if not clean:
            continue
        if len(clean.split()) in {2, 3} and not re.search(r"\d|@|http", clean, re.I):
            if all(part[0].isupper() for part in clean.split() if part):
                return clean
    return None


def infer_location(text: str) -> str | None:
    match = re.search(r"(?:location|based in|address)[:\s]+([A-Za-z ,]+)", text, re.I)
    if match:
        return match.group(1).strip()
    for line in text.splitlines()[:6]:
        if "," in line and not re.search(r"@|\d", line):
            return line.strip()
    return None


def extract_skills_from_text(text: str) -> list[str]:
    lower = text.lower()
    found = {normalize_skill(skill) for skill in COMMON_SKILLS if skill in lower}

    list_candidates = re.findall(r"(?:skills|technologies|tooling)[:\s]+(.+)", text, re.I)
    for candidate in list_candidates:
        for item in re.split(r"[,|/•·]", candidate):
            normalized = normalize_skill(item)
            if normalized and len(normalized) > 1:
                found.add(normalized)

    return sorted(found)


def infer_years_experience(text: str) -> float:
    explicit = re.search(r"(\d+)\+?\s+years? of experience", text, re.I)
    if explicit:
        return float(explicit.group(1))

    years = sorted({int(year) for year in re.findall(r"\b(19\d{2}|20\d{2})\b", text)})
    if len(years) >= 2:
        return float(max(years) - min(years))
    return 0.0


def infer_companies(experience_text: str) -> list[str]:
    companies: list[str] = []
    for line in experience_text.splitlines():
        clean = line.strip(" -|")
        if re.search(r"\b(19\d{2}|20\d{2})\b", clean):
            company = re.split(r"\b(19\d{2}|20\d{2})\b", clean)[0].strip(" -|,")
            if company and company not in companies and len(company.split()) <= 6:
                companies.append(company)
    return companies[:8]


def infer_education(education_text: str) -> list[str]:
    degrees = []
    for line in education_text.splitlines():
        if re.search(r"\b(B\.?Sc|M\.?Sc|Bachelor|Master|PhD|Doctor|Diploma|Certificate)\b", line, re.I):
            degrees.append(line.strip())
    return degrees[:6]


def infer_certifications(text: str) -> list[str]:
    certs = []
    for line in text.splitlines():
        if re.search(r"\b(certified|certification|aws certified|google professional|scrum master)\b", line, re.I):
            certs.append(line.strip())
    return certs[:8]


def infer_languages(section_text: str) -> list[str]:
    parts = [part.strip() for part in re.split(r"[,|/•·]", section_text) if part.strip()]
    return parts[:10]


def infer_work_history(experience_text: str) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    lines = [line.strip(" -|") for line in experience_text.splitlines() if line.strip()]
    if not lines:
        return entries

    year_pattern = re.compile(r"\b(19\d{2}|20\d{2})\b")
    current_entry: dict[str, Any] | None = None

    for line in lines:
        has_year = bool(year_pattern.search(line))
        if has_year:
            if current_entry:
                entries.append(current_entry)

            date_match = re.search(r"\b(19\d{2}|20\d{2}).{0,18}(present|current|19\d{2}|20\d{2})\b", line, re.I)
            date_range = date_match.group(0) if date_match else None
            head = line if not date_match else line.replace(date_match.group(0), "").strip(" -|,")

            role_title = None
            employer = head
            if "|" in head:
                parts = [part.strip() for part in head.split("|") if part.strip()]
                if len(parts) >= 2:
                    employer, role_title = parts[0], parts[1]
            elif " at " in head.lower():
                role_fragment, employer_fragment = re.split(r"\bat\b", head, maxsplit=1, flags=re.I)
                role_title = role_fragment.strip(" -|,")
                employer = employer_fragment.strip(" -|,")
            elif " - " in head:
                parts = [part.strip() for part in head.split(" - ") if part.strip()]
                if len(parts) >= 2:
                    employer, role_title = parts[0], parts[1]

            current_entry = {
                "employer": employer or None,
                "role_title": role_title,
                "date_range": date_range,
                "highlights": [],
                "raw_excerpt": line,
            }
        elif current_entry:
            current_entry.setdefault("highlights", []).append(line)

    if current_entry:
        entries.append(current_entry)

    for entry in entries:
        entry["highlights"] = entry.get("highlights", [])[:4]
    return entries[:10]


def infer_projects(project_text: str) -> list[dict[str, Any]]:
    projects: list[dict[str, Any]] = []
    blocks = [block.strip() for block in re.split(r"\n{2,}", project_text) if block.strip()]
    if not blocks:
        lines = [line.strip() for line in project_text.splitlines() if line.strip()]
        blocks = lines[:6]

    for block in blocks[:6]:
        lines = [line.strip(" -•") for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        name = lines[0][:120]
        details = " ".join(lines[1:])[:280] if len(lines) > 1 else None
        projects.append({"name": name, "details": details})
    return projects


def infer_profile_highlights(summary: str, work_history: list[dict[str, Any]], skills: list[str]) -> list[str]:
    highlights: list[str] = []
    if summary:
        sentences = [sentence.strip() for sentence in re.split(r"(?<=[.!?])\s+", summary) if sentence.strip()]
        highlights.extend(sentences[:2])
    if work_history:
        latest_role = work_history[0]
        if latest_role.get("role_title") and latest_role.get("employer"):
            highlights.append(f"Recent role: {latest_role['role_title']} at {latest_role['employer']}")
    if skills:
        highlights.append(f"Core skills: {', '.join(skills[:5])}")
    return highlights[:5]


def infer_domain_expertise(raw_text: str, skills: list[str]) -> list[str]:
    lower = raw_text.lower()
    domains = {
        "backend_platform": ["fastapi", "backend", "api", "microservice", "docker", "kubernetes"],
        "frontend_product": ["react", "typescript", "design system", "accessibility", "frontend"],
        "machine_learning": ["machine learning", "ml", "llm", "rag", "tensorflow", "pytorch"],
        "data_platform": ["sql", "airflow", "analytics", "warehouse", "pipeline"],
        "cloud_infrastructure": ["aws", "azure", "gcp", "terraform", "linux"],
    }
    matches = []
    joined_skills = " ".join(skills).lower()
    for label, tokens in domains.items():
        if any(token in lower or token in joined_skills for token in tokens):
            matches.append(label)
    return matches[:5]


def extract_structured_profile_heuristic(raw_text: str, sections: dict[str, str]) -> dict[str, Any]:
    skills = extract_skills_from_text(raw_text)
    experience_text = sections.get("experience", raw_text)
    education_text = sections.get("education", "")
    languages_text = sections.get("languages", "")
    projects_text = sections.get("projects", "")
    summary = sections.get("summary", "")
    work_history = infer_work_history(experience_text)

    return {
        "name": infer_name(raw_text),
        "email": extract_email(raw_text),
        "phone": extract_phone(raw_text),
        "location": infer_location(raw_text),
        "years_experience": infer_years_experience(raw_text),
        "summary": summary[:400] if summary else None,
        "companies": infer_companies(experience_text),
        "education": infer_education(education_text),
        "skills": skills,
        "certifications": infer_certifications(sections.get("certifications", raw_text)),
        "languages": infer_languages(languages_text),
        "work_history": work_history,
        "projects": infer_projects(projects_text),
        "profile_highlights": infer_profile_highlights(summary, work_history, skills),
        "domain_expertise": infer_domain_expertise(raw_text, skills),
    }


def parse_resume_payload(
    pdf_path: Path,
    thumbnail_path: Path,
    profile: dict[str, Any] | None = None,
) -> ParsedResumePayload:
    raw_text, pages = extract_text_from_pdf(pdf_path)
    sections = detect_sections(raw_text)
    structured_profile = profile or extract_structured_profile_heuristic(raw_text, sections)
    chunks = build_chunks(sections, pages, structured_profile)
    thumbnail = create_thumbnail(pdf_path, thumbnail_path)
    return ParsedResumePayload(
        raw_text=raw_text,
        sections=sections,
        chunks=chunks,
        thumbnail_path=thumbnail,
        structured_profile=structured_profile,
    )


def payload_to_chunk_dicts(chunks: list[ResumeChunkPayload]) -> list[dict[str, Any]]:
    return [asdict(chunk) for chunk in chunks]
