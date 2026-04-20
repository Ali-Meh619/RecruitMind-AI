from __future__ import annotations

import argparse
import textwrap
import time
from io import BytesIO

import requests
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

# ---------------------------------------------------------------------------
# Demo roles & resumes (original quick samples)
# ---------------------------------------------------------------------------
RESUMES = [
    (
        "sarah_chen.pdf",
        [
            "Sarah Chen",
            "sarah@example.com | +1 555 200 1000 | Vancouver, BC",
            "Summary",
            "Senior platform engineer with 8 years in Python, FastAPI, AWS, Docker, and Kubernetes.",
            "Experience",
            "Nimbus Labs 2021-2025 Senior Platform Engineer led API modernization and platform mentoring.",
            "Northstar Cloud 2017-2021 Software Engineer built Python services and AWS infrastructure.",
            "Skills",
            "Python, FastAPI, AWS, Docker, Kubernetes, SQL, Leadership",
        ],
    ),
    (
        "maya_patel.pdf",
        [
            "Maya Patel",
            "maya@example.com | +1 555 900 1111 | Seattle, WA",
            "Summary",
            "Frontend engineer with 6 years in React, TypeScript, and analytics dashboards.",
            "Experience",
            "Orbit UI 2020-2025 Senior Frontend Engineer led design systems and analytics tooling.",
            "Skills",
            "React, TypeScript, JavaScript, Accessibility, Design Systems",
        ],
    ),
    (
        "isaac_morgan.pdf",
        [
            "Isaac Morgan",
            "isaac@example.com | +1 555 882 0088 | New York, NY",
            "Summary",
            "Machine learning engineer with 7 years in Python, AWS, data pipelines, and LLM evaluation.",
            "Experience",
            "Axiom AI 2021-2025 Staff ML Engineer built RAG systems and evaluation harnesses.",
            "Helios Data 2018-2021 ML Engineer created model pipelines and deployment tooling.",
            "Skills",
            "Python, AWS, ML, LLM, Docker, Airflow, Data Analysis",
        ],
    ),
]

JOBS = [
    {
        "title": "Senior Python Platform Engineer",
        "department": "Platform",
        "seniority_level": "Senior",
        "description_text": "Own Python and FastAPI backend services, AWS infrastructure, and Docker-based delivery.",
        "required_skills": ["Python", "FastAPI", "AWS", "Docker"],
        "preferred_skills": ["Kubernetes", "Leadership"],
        "is_active": True,
    },
    {
        "title": "Senior Frontend Engineer",
        "department": "Product Engineering",
        "seniority_level": "Senior",
        "description_text": "Lead React and TypeScript delivery, improve analytics UX, and own design systems.",
        "required_skills": ["React", "TypeScript", "JavaScript"],
        "preferred_skills": ["Accessibility", "Analytics"],
        "is_active": True,
    },
]

# ---------------------------------------------------------------------------
# Five comprehensive ML roles (depth similar to an advanced R&D / quantum-AI style JD)
# ---------------------------------------------------------------------------
ML_JOBS = [
    {
        "title": "Senior Applied ML Engineer – Agentic AI & Research Automation",
        "department": "AI Research",
        "seniority_level": "Senior",
        "description_text": """
We build automation stacks that accelerate discovery, optimization, and validation across research and product.
You sit at the intersection of machine learning, systems engineering, and scientific workflows. You will partner
with researchers and platform engineers to ship reliable agentic systems that execute multi-step research tasks,
instrument experiments, and close feedback loops at scale.

Core responsibilities: design and implement agentic workflows using modern orchestration (LangGraph, temporal
workflows, or equivalent), tool-use LLMs, retrieval and structured memory, and human-in-the-loop approvals;
build evaluation harnesses for task success, safety, and latency; create RL and simulation-style environments
where appropriate to train or stress-test reasoning policies; integrate with internal data stores, experiment
trackers, and notebook tooling; harden pipelines for observability, cost controls, and reproducibility.

You should be comfortable owning features end-to-end—from problem framing and metrics to production rollout.
We expect rigorous experimentation, clear documentation, and pragmatic trade-offs between research ambition and
operational reliability.
""".strip(),
        "required_skills": [
            "Python",
            "PyTorch or TensorFlow",
            "LLM application engineering",
            "RAG and embeddings",
            "Agentic AI / tool orchestration",
            "Distributed systems basics",
            "SQL",
            "API design",
            "Experiment tracking",
            "Evaluation methodology",
            "Git",
        ],
        "preferred_skills": [
            "Reinforcement learning",
            "CUDA / performance tuning",
            "Kubernetes",
            "LangChain / LangGraph",
            "Vector databases",
            "Research software experience",
            "Technical leadership",
        ],
        "is_active": True,
    },
    {
        "title": "Staff ML Engineer – Multimodal Foundation Models",
        "department": "Foundation Models",
        "seniority_level": "Staff",
        "description_text": """
Lead the design, training, and deployment of multimodal models that combine vision, language, and structured
signals for customer-facing products. You will guide dataset curation, model architecture choices, scaling
strategy, and post-training alignment. Work spans pretraining objectives, instruction tuning, preference
optimization, and efficient inference.

Responsibilities: define data and compute budgets; implement training stacks on GPU clusters; improve data
quality pipelines and filtering; ship efficient inference (quantization, speculative decoding, batching); partner
with product on latency/quality trade-offs; mentor engineers on best practices for reproducible ML.

We value strong first-principles thinking, deep implementation skill, and the ability to communicate complex
model behavior to cross-functional partners.
""".strip(),
        "required_skills": [
            "Deep learning",
            "Transformers",
            "Vision-language models",
            "PyTorch",
            "Distributed training",
            "Data engineering for ML",
            "Python",
            "CUDA",
            "Model evaluation",
            "ML safety basics",
        ],
        "preferred_skills": [
            "Mixture-of-experts",
            "Low-rank adaptation (LoRA/QLoRA)",
            "Triton / custom kernels",
            "JAX",
            "Paper reading and prototyping",
            "Technical mentorship",
        ],
        "is_active": True,
    },
    {
        "title": "Principal MLOps Engineer – GenAI Platform & LLM Lifecycle",
        "department": "ML Platform",
        "seniority_level": "Principal",
        "description_text": """
Own the platform that powers fine-tuning, evaluation, deployment, and monitoring of large models across the
company. You will define standards for model registries, prompt/version governance, CI for ML, and safe rollout
patterns (canary, shadow traffic, automated rollbacks).

Responsibilities: build and operate training and serving infrastructure (Kubernetes, GPU pools, autoscaling);
integrate feature stores and vector indices; implement observability for drift, quality, and cost; partner with
security for secrets, PII handling, and audit trails; drive roadmap for developer experience (SDKs, templates,
golden-path notebooks).

This role requires senior judgment on reliability, security, and velocity—and the hands-on ability to implement
critical path systems.
""".strip(),
        "required_skills": [
            "Kubernetes",
            "Python",
            "Terraform or equivalent IaC",
            "CI/CD",
            "GPU serving (vLLM, Triton, or similar)",
            "Monitoring and SLOs",
            "MLflow or similar",
            "SQL",
            "API gateways",
            "Security awareness",
        ],
        "preferred_skills": [
            "Ray",
            "Kafka",
            "Feature stores",
            "Cost optimization for LLM workloads",
            "FinOps",
            "Staff-level architecture",
        ],
        "is_active": True,
    },
    {
        "title": "Lead ML Scientist – Graph ML & Spatiotemporal Forecasting",
        "department": "Applied Research",
        "seniority_level": "Lead",
        "description_text": """
Drive graph neural networks, spatiotemporal modeling, and forecasting for network, mobility, and operations
use cases. You will translate ambiguous business problems into measurable ML formulations, prototype novel
architectures, and ship models that run reliably on streaming and batch data.

Responsibilities: design graph construction, sampling, and scalable training; combine sequence models (temporal
transformers, state-space models) with graph convolutions or message passing; validate on realistic baselines;
document assumptions and failure modes; collaborate with data science and engineering on deployment and
monitoring.

Ideal candidates combine publications-quality depth with pragmatic delivery experience.
""".strip(),
        "required_skills": [
            "Graph neural networks",
            "Time series / forecasting",
            "PyTorch",
            "Geometric deep learning",
            "Python",
            "Statistics",
            "Optimization",
            "Experimental design",
            "Scientific writing",
        ],
        "preferred_skills": [
            "Spatiotemporal transformers",
            "Causal awareness in modeling",
            "Large-scale graph processing",
            "Streaming data (Flink/Spark)",
            "Open-source contributions",
        ],
        "is_active": True,
    },
    {
        "title": "Senior Research Engineer – Deep RL & High-Fidelity Simulation",
        "department": "Autonomy & Simulation",
        "seniority_level": "Senior",
        "description_text": """
Build reinforcement learning systems trained in rich simulators and transferred carefully to constrained real
world settings. You will own environment design, reward shaping analysis, policy optimization, sim-to-real
mitigations, and evaluation protocols that stress robustness and safety.

Responsibilities: implement fast sim integrations and parallel rollouts; apply modern RL (PPO, SAC, offline RL,
model-based methods) at scale; develop benchmarking suites and regression tests for policies; collaborate with
controls and robotics engineers on hardware constraints; communicate risk and verification gaps clearly.

We need engineers who love rigorous experimentation and can bridge research papers with dependable software.
""".strip(),
        "required_skills": [
            "Reinforcement learning",
            "Python",
            "PyTorch",
            "Simulation APIs",
            "Parallel computing",
            "C++ (performance paths)",
            "Experiment management",
            "Probability",
            "Systems debugging",
        ],
        "preferred_skills": [
            "Isaac Gym / MuJoCo / similar",
            "Imitation learning",
            "Offline RL",
            "Robotics middleware",
            "Publication track record",
        ],
        "is_active": True,
    },
]

# ---------------------------------------------------------------------------
# Eight comprehensive ML resumes (Ali-style: dense summary, education, pubs, experience)
# Each entry: (filename, list of paragraphs; wrapped into PDF lines)
# ---------------------------------------------------------------------------
ML_RESUMES: list[tuple[str, list[str]]] = [
    (
        "nora_elamin_ml_resume.pdf",
        [
            "Nora El-Amin, PhD",
            "Montreal, QC, Canada | nora.elamin@example.com | +1 514 555 0142 | linkedin.com/in/noraelamin | github.com/nelamin",
            (
                "Hands-on experience in graph neural networks, large-scale retrieval, and LLM grounding for "
                "scientific literature. Built RAG stacks with hybrid sparse-dense retrieval, citation-aware "
                "reranking, and structured extraction into knowledge graphs. Strong in PyTorch, PyG, CUDA "
                "profiling, and production FastAPI services."
            ),
            (
                "Programming: Python (PyTorch, PyG, Transformers, vLLM, Ray), C++ (performance kernels), SQL, "
                "Rust (services), Docker, Kubernetes, MLflow, Weights & Biases, OpenTelemetry."
            ),
            "EXPERIENCE",
            (
                "Helix Cognition Labs — Staff ML Engineer (2022–Present), Montreal. Led graph-augmented RAG for "
                "R&D assistants; reduced hallucination rate on internal benchmarks by 34% via constrained "
                "decoding and graph consistency checks; managed on-call for GPU inference tier (vLLM, Triton)."
            ),
            (
                "Northbeam Analytics — Senior ML Engineer (2019–2022), Toronto. Shipped spatiotemporal GNNs for "
                "supply-chain risk; scaled training to multi-node with gradient checkpointing and activation "
                "checkpointing; partnered with data eng on streaming feature stores."
            ),
            "EDUCATION",
            (
                "McGill University — PhD Computer Science (2015–2019). Thesis: \"Adaptive Message Passing for "
                "Heterogeneous Industrial Graphs with Missing Attributes.\" Committee best dissertation award."
            ),
            "McGill University — BSc Honours Mathematics & Computer Science (2011–2015).",
            "SELECTED PUBLICATIONS",
            (
                "N. El-Amin et al., \"Structured Memory for Long-Horizon Retrieval QA,\" NeurIPS Workshop on "
                "Table Representation Learning, 2023."
            ),
            (
                "N. El-Amin & P. Lefevre, \"Budgeted Graph Samplers for Billion-Edge Corpora,\" IEEE TPAMI, 2021."
            ),
        ],
    ),
    (
        "james_okonkwo_ml_resume.pdf",
        [
            "James Okonkwo, MASc",
            "Detroit, MI, USA | j.okonkwo@example.com | +1 313 555 0288 | linkedin.com/in/jamesokonkwo",
            (
                "Computer vision and multimodal ML engineer focused on perception for ADAS and manufacturing QA. "
                "Experience with ViTs, DETR-family detectors, self-supervised pretraining, and on-device quantization "
                "(INT8, QAT). Comfortable bridging research prototypes with automotive-grade validation."
            ),
            (
                "Tools: Python, PyTorch, ONNX Runtime, TensorRT, OpenCV, ROS2 basics, Docker, Jenkins, MATLAB."
            ),
            "EXPERIENCE",
            (
                "Aurora Lane Automotive — Principal Computer Vision Engineer (2021–Present), Detroit. Owns 2D/3D "
                "fusion module for lane and obstacle reasoning; built auto-labeling pipelines using weak "
                "supervision; led functional safety documentation for ML subsystems (ISO 26262 interface)."
            ),
            (
                "Forge Robotics — ML Engineer (2018–2021), Ann Arbor. Developed defect detection on high-res line "
                "scans; reduced false positives 41% via calibrated conformal thresholds; deployed edge models on "
                "NVIDIA Jetson."
            ),
            "EDUCATION",
            (
                "University of Michigan — MASc Robotics (2016–2018). Thesis: \"Transformer-Based Inspection Under "
                "Extreme Lighting Variance.\""
            ),
            "University of Michigan — BSE Electrical Engineering (2012–2016).",
            "PATENTS & PUBLICATIONS",
            (
                "J. Okonkwo et al., US Patent 11,842,391, \"Adaptive Exposure Normalization for Industrial "
                "Sensors,\" 2024."
            ),
            (
                "J. Okonkwo & L. Patel, \"Contrastive Pretraining for Rare Defect Discovery,\" WACV, 2020."
            ),
        ],
    ),
    (
        "rina_nakamura_ml_resume.pdf",
        [
            "Rina Nakamura, PhD",
            "Seattle, WA, USA | rina.nakamura@example.com | +1 206 555 0314 | github.com/rnakamura",
            (
                "NLP researcher and applied scientist specializing in alignment, instruction tuning, and "
                "multilingual evaluation. Experience building red-teaming harnesses, preference optimization "
                "(DPO/ORPO-style), and safety classifiers with human feedback loops."
            ),
            (
                "Stack: Python, JAX, PyTorch, TPU workflows, Hugging Face ecosystem, BigQuery, Kubernetes, "
                "Weights & Biases, custom evaluation sandboxes."
            ),
            "EXPERIENCE",
            (
                "Cedar Intelligence — Staff Applied Scientist (2020–Present), Seattle. Drives post-training for "
                "customer-facing assistants; built scalable preference data collection; shipped guardrail "
                "ensembles reducing policy violations in production by 28% quarter-over-quarter."
            ),
            (
                "NTT Research — Research Intern (Summer 2019), Sunnyvale. Probed scaling laws for low-resource "
                "Japanese-English translation with adapter fusion."
            ),
            "EDUCATION",
            (
                "University of Washington — PhD Computer Science (2015–2020). Thesis: \"Calibrated Uncertainty for "
                "Neural Machine Translation Under Distribution Shift.\""
            ),
            "University of Tokyo — BEng Information Science (2011–2015). Exchange at EPFL.",
            "SELECTED PUBLICATIONS",
            (
                "R. Nakamura et al., \"Preference Landscapes for Dialogue Safety,\" ACL, 2022."
            ),
            (
                "R. Nakamura & M. Stone, \"Uncertainty-Aware Decoding for Low-Resource MT,\" EMNLP, 2019."
            ),
        ],
    ),
    (
        "diego_salinas_ml_resume.pdf",
        [
            "Diego Salinas",
            "Austin, TX, USA | diego.salinas@example.com | +1 512 555 0199 | linkedin.com/in/diegosalinasml",
            (
                "MLOps and ML platform engineer with focus on LLM lifecycle: fine-tuning, evaluation gates, "
                "serving, and FinOps. Built GPU scheduling layers, model registries, and CI pipelines that treat "
                "prompts and weights as versioned artifacts."
            ),
            (
                "Tech: Python, Go, Kubernetes, Helm, Argo CD, Terraform, Ray Train/ Serve, Kafka, PostgreSQL, "
                "Prometheus, Grafana, OpenTelemetry, Vault."
            ),
            "EXPERIENCE",
            (
                "Nimbus Scale AI — Principal MLOps Engineer (2019–Present), Austin. Owns multi-tenant training "
                "platform; implemented spot GPU reclaim with checkpoint resume; standardized canary deploys for "
                "LLM endpoints with automated rollback on quality regressions."
            ),
            (
                "Riverstone Cloud — Senior Software Engineer ML Infra (2015–2019), Dallas. Migrated batch scoring "
                "to Kubernetes; cut inference cost 22% via autoscaling profiles and request batching."
            ),
            "EDUCATION",
            "University of Texas at Austin — MS Computer Science (Machine Learning track) (2013–2015).",
            "Tecnológico de Monterrey — BSc Computer Systems (2009–2013).",
            "CERTIFICATIONS",
            "CKA (Certified Kubernetes Administrator), 2021.",
            "AWS Solutions Architect – Professional, 2020.",
        ],
    ),
    (
        "priya_krishnan_ml_resume.pdf",
        [
            "Priya Krishnan, PhD",
            "Boston, MA, USA | priya.krishnan@example.com | +1 617 555 0271 | github.com/priyakrishnan",
            (
                "Data scientist and causal inference specialist for experimentation, uplift modeling, and "
                "trustworthy decision support. Combines modern ML with econometrics: double machine learning, "
                "instrumental variables, synthetic controls, and Bayesian hierarchical models."
            ),
            (
                "Languages & tools: Python (PyMC, Stan, scikit-learn, XGBoost, Spark), R, SQL, dbt, Airflow, "
                "Looker, Snowflake."
            ),
            "EXPERIENCE",
            (
                "Lumen Retail — Director of Data Science (2021–Present), Boston. Owns company-wide experiment "
                "platform; introduced sequential testing and variance reduction (CUPED); advised execs on "
                "incrementality of $200M+ annual marketing spend."
            ),
            (
                "Harbor FinTech — Lead Data Scientist (2017–2021), New York. Built credit risk models with "
                "regulatory documentation; implemented monotonic constraints and fairness monitoring dashboards."
            ),
            "EDUCATION",
            (
                "MIT — PhD Economics & Statistics (2012–2017). Dissertation: \"Partial Identification in "
                "High-Dimensional Treatment Effect Estimation.\""
            ),
            "IIT Madras — BTech Engineering Physics (2008–2012).",
            "SELECTED PUBLICATIONS",
            (
                "P. Krishnan & S. Adebayo, \"Robust Uplift Under Network Interference,\" Journal of Causal "
                "Inference, 2020."
            ),
        ],
    ),
    (
        "oliver_berg_ml_resume.pdf",
        [
            "Oliver Berg, PhD",
            "Zurich, Switzerland | oliver.berg@example.com | +41 44 555 0160 | linkedin.com/in/oliverberg-rl",
            (
                "Research engineer in deep reinforcement learning and simulation-heavy training for robotics and "
                "digital twins. Experience with distributed rollouts, model-based RL, offline RL from logged "
                "trajectories, and sim-to-real calibration."
            ),
            (
                "Core stack: Python, PyTorch, C++, MuJoCo, Isaac-style sim integrations, Ray RLlib (custom), "
                "Docker, Linux real-time tuning basics."
            ),
            "EXPERIENCE",
            (
                "Alpine Motion AG — Senior RL Engineer (2020–Present), Zurich. Trains manipulation policies in "
                "high-fidelity sim; built domain randomization curriculum; reduced sim-to-real transfer gap on "
                "pick-place tasks by 19% via adaptive dynamics identification."
            ),
            (
                "European Space Agency Young Graduate Trainee (2018–2020), Noordwijk. RL for satellite attitude "
                "scheduling under constraints; co-authored internal tech note on safe policy iteration."
            ),
            "EDUCATION",
            (
                "ETH Zurich — PhD Robotics (2014–2018). Thesis: \"Risk-Sensitive RL for Contact-Rich Manipulation "
                "with Uncertain Dynamics.\""
            ),
            "TU Munich — MSc Mechatronics (2012–2014).",
            "SELECTED PUBLICATIONS",
            (
                "O. Berg et al., \"Calibrated Sim-to-Real with Latent Dynamics Priors,\" CoRL, 2019."
            ),
        ],
    ),
    (
        "fatima_alhassan_ml_resume.pdf",
        [
            "Fatima Al-Hassan, MASc",
            "London, UK | fatima.alhassan@example.com | +44 20 7946 0822 | github.com/falhassan-ts",
            (
                "Machine learning engineer focused on time-series forecasting, anomaly detection, and probabilistic "
                "models for trading and risk analytics. Combines state-space models, transformers for sequences, "
                "and classical signal processing."
            ),
            (
                "Software: Python (PyTorch, Pyro, statsmodels), kdb+/q basics, Spark, Airflow, Docker, AWS (SageMaker)."
            ),
            "EXPERIENCE",
            (
                "Meridian Quant Research — Lead ML Engineer (2019–Present), London. Owns intraday forecasting "
                "ensemble; introduced conformalized prediction intervals for desk risk limits; mentors three "
                "junior ML engineers."
            ),
            (
                "Gulfstream Energy Analytics — Data Scientist (2016–2019), Dubai. Built demand forecasting at scale "
                "with exogenous shocks; integrated weather and geopolitical features."
            ),
            "EDUCATION",
            (
                "Imperial College London — MASc Computing (Machine Learning) (2014–2016). Thesis: \"Graph-Mamba "
                "Hybrids for Multivariate Market Microstructure.\""
            ),
            "American University of Sharjah — BSc Computer Engineering (2010–2014).",
            "SELECTED PUBLICATIONS",
            (
                "F. Al-Hassan & R. Cole, \"Adaptive Spectral Windows for Nonstationary Financial Series,\" IEEE "
                "ICASSP, 2024."
            ),
        ],
    ),
    (
        "chen_wei_ml_resume.pdf",
        [
            "Chen Wei, PhD",
            "Singapore | chen.wei@example.com | +65 6123 4400 | linkedin.com/in/chenwei-medml",
            (
                "Medical imaging ML researcher: multimodal fusion (CT/MRI/pathology reports), segmentation, "
                "weak supervision, and federated learning for privacy-sensitive hospitals. Strong publication "
                "record and experience deploying models under clinical IT constraints."
            ),
            (
                "Tools: Python, MONAI, nnU-Net, PyTorch, ITK/SimpleITK, DICOM pipelines, ONNX, Kubernetes on-prem."
            ),
            "EXPERIENCE",
            (
                "Pacific Health AI — Principal Scientist (2018–Present), Singapore. Leads multimodal oncology "
                "product; achieved 0.91 Dice on external validation after domain adaptation; coordinates IRB "
                "documentation and audit trails."
            ),
            (
                "National University Hospital — Research Fellow (2016–2018), Singapore. Developed report-guided "
                "attention for lesion detection; deployed pilot in radiology reading room."
            ),
            "EDUCATION",
            (
                "National University of Singapore — PhD Biomedical Engineering (2011–2016). Thesis: \"Weakly "
                "Supervised 3D Segmentation with Text Priors from Radiology Reports.\""
            ),
            "Zhejiang University — BEng Biomedical Engineering (2007–2011).",
            "SELECTED PUBLICATIONS",
            (
                "C. Wei et al., \"Federated Fine-Tuning with Differential Privacy for Chest CT,\" MICCAI, 2023."
            ),
            (
                "C. Wei & H. Tan, \"Report-Guided Attention for Lesion Localization,\" Medical Image Analysis, 2019."
            ),
        ],
    ),
]


def paragraphs_to_pdf_lines(paragraphs: list[str]) -> list[str]:
    """Turn resume paragraphs into wrapped lines for simple PDF rendering."""
    lines: list[str] = []
    for block in paragraphs:
        block = block.strip()
        if not block:
            lines.append("")
            continue
        lines.extend(
            textwrap.wrap(
                block,
                width=96,
                break_long_words=True,
                break_on_hyphens=True,
            )
        )
        lines.append("")
    return lines


def wait_for_all_resumes_parsed(
    session: requests.Session,
    base_url: str,
    *,
    timeout_sec: float = 300.0,
    poll_sec: float = 0.75,
) -> None:
    """Upload queues background parsing; analysis requires parse_status == 'done' for every resume."""
    deadline = time.monotonic() + timeout_sec
    last_pending: list[str] = []
    while time.monotonic() < deadline:
        rows = session.get(f"{base_url}/api/resumes/", timeout=120).json()
        pending = [
            f"{r.get('filename', r.get('id'))} ({r.get('parse_status', '?')})"
            for r in rows
            if r.get("parse_status") != "done"
        ]
        last_pending = pending
        if not pending:
            return
        time.sleep(poll_sec)
    raise RuntimeError(
        "Timed out waiting for resume parsing to finish. Still pending: "
        + ", ".join(last_pending[:15])
        + ("…" if len(last_pending) > 15 else "")
    )


def build_pdf(lines: list[str]) -> bytes:
    buffer = BytesIO()
    pdf = canvas.Canvas(buffer, pagesize=letter)
    _, page_height = letter
    left = 54
    line_height = 14
    bottom_margin = 56
    y = page_height - 56

    for line in lines:
        if y < bottom_margin:
            pdf.showPage()
            y = page_height - 56
        pdf.drawString(left, y, line[:500])
        y -= line_height

    pdf.save()
    return buffer.getvalue()


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed RecruitMind demo data into a running backend.")
    parser.add_argument("--base-url", default="http://localhost:8000", help="Backend base URL")
    args = parser.parse_args()

    session = requests.Session()
    existing_resume_rows = session.get(f"{args.base_url}/api/resumes/", timeout=60).json()
    existing_resumes = {item["filename"] for item in existing_resume_rows}
    existing_jobs = {
        item["title"] for item in session.get(f"{args.base_url}/api/jobs/", timeout=60).json()
    }

    all_resume_specs: list[tuple[str, list[str]]] = [
        *RESUMES,
        *[(fn, paragraphs_to_pdf_lines(paras)) for fn, paras in ML_RESUMES],
    ]

    uploaded_ids = []
    for filename, lines in all_resume_specs:
        if filename in existing_resumes:
            continue
        response = session.post(
            f"{args.base_url}/api/resumes/upload",
            files={"files": (filename, build_pdf(lines), "application/pdf")},
            timeout=120,
        )
        response.raise_for_status()
        uploaded_ids.extend([item["id"] for item in response.json()])

    all_jobs = [*JOBS, *ML_JOBS]
    job_ids = []
    for job in all_jobs:
        if job["title"] in existing_jobs:
            continue
        response = session.post(f"{args.base_url}/api/jobs/", json=job, timeout=60)
        response.raise_for_status()
        job_ids.append(response.json()["id"])

    if uploaded_ids or job_ids:
        print("Waiting until every resume in the library has parse_status=done (required for analysis)…")
        wait_for_all_resumes_parsed(session, args.base_url)

    analysis_resume_ids = [item["id"] for item in session.get(f"{args.base_url}/api/resumes/", timeout=60).json()]
    if not analysis_resume_ids:
        print("No resumes in library; skipping candidate pool and analysis.")
        print(
            f"Seeded {len(uploaded_ids)} new resume file(s) and {len(job_ids)} new job(s). "
            f"(Skipped files/jobs that already exist.)"
        )
        return

    # Analysis returns 409 if any resume is still parsing; attaching candidates uses the same rule.
    # Also, a failed analysis run never calls ensure_job_candidates — so populate pools explicitly.
    seeded_titles = {job["title"] for job in all_jobs}
    jobs_rows = session.get(f"{args.base_url}/api/jobs/", timeout=60).json()
    attached = 0
    for row in jobs_rows:
        if row.get("title") not in seeded_titles:
            continue
        response = session.post(
            f"{args.base_url}/api/jobs/{row['id']}/candidates/",
            json={"resume_ids": analysis_resume_ids, "source": "demo_seed", "stage": "sourced"},
            timeout=120,
        )
        response.raise_for_status()
        attached += 1
    if attached:
        print(f"Attached full resume library to {attached} seeded role(s) (candidate pool).")

    for job_id in job_ids:
        response = session.post(
            f"{args.base_url}/api/analyze/job/{job_id}",
            json={"resume_ids": analysis_resume_ids},
            timeout=120,
        )
        response.raise_for_status()

    print(
        f"Seeded {len(uploaded_ids)} new resume file(s) and {len(job_ids)} new job(s). "
        f"(Skipped files/jobs that already exist.)"
    )


if __name__ == "__main__":
    main()
