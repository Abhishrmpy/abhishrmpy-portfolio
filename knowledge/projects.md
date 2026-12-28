# Projects

<!--
INTERNAL GUIDANCE — NEVER DISPLAYED AND NEVER SENT TO THE LLM

- Only projects written below this comment block are public.
- Project status must be accurate: Proposed, In progress, or Implemented.
- Never add invented repository URLs, live demos, screenshots, metrics,
  benchmarks, or implementation claims.
- Empty or missing optional fields are hidden automatically.
- GitHub, live demo, and API documentation buttons appear only for valid
  http(s) URLs.

PROJECT TEMPLATE

## Project Name — Short Tagline

- **Status:** Proposed | In progress | Implemented
- **Tech Stack:** Technology 1, Technology 2, Technology 3
- **Repository:** https://github.com/username/repository
- **Live Demo:** https://example.com
- **API Documentation:** https://example.com/docs

### Overview

A short, factual description of the problem and the proposed or implemented solution.

### Key Features

- Feature one
- Feature two

### Architecture

Optional text. Add an editable Mermaid architecture diagram in a fenced code block tagged mermaid (see the diagrams inside the projects below for the syntax).

### API Endpoints

| Method | Path | Description |
| --- | --- | --- |
| GET | /example | Example endpoint |

### Database Design

Optional tables, relationships, or data-flow notes.

### Challenges

Optional implementation challenges and how they were addressed.

### Technical Results

Optional verified results only. Do not add estimates or unverified numbers.

Screenshots: add image files under knowledge/images/projects/ and reference them
inside any section as ![Alt text](/media/projects/file-name.png).

Separate "Implemented Features" and "Proposed Features" sections may be used
when a project contains both implemented and planned functionality.

END OF INTERNAL GUIDANCE
-->

## InternSetu — Intelligent Internship Discovery Platform

- **Status:** Proposed
- **Tech Stack:** Python, FastAPI, Pydantic, PostgreSQL, LLM APIs, PDF/DOCX Parsers

### Overview

An intelligent recruitment automation platform combining AI-powered résumé processing, structured data extraction, internship discovery, candidate matching, and personalized job notifications.

### Key Features

- PDF and DOCX résumé processing.
- LLM-powered text extraction and structured data transformation.
- Pydantic schema validation and typed JSON responses.
- Internship discovery from authorized job data sources.
- Candidate profile matching.
- Personalized job notifications.
- CSV bulk uploads.
- Asynchronous background job queues.
- Batch processing, result storage, and structured data exports.

### Architecture

High-level proposed architecture.

```mermaid
flowchart LR
    User[Recruiter / Candidate] --> API[FastAPI API]
    API --> Parse[PDF / DOCX Resume Parsing]
    Parse --> LLM[LLM APIs]
    LLM --> Validate[Pydantic Validation]
    Validate --> DB[(PostgreSQL)]
    Sources[Authorized Internship Sources] --> Discovery[Internship Discovery]
    Discovery --> Match[Candidate Matching]
    DB --> Match
    Match --> Queue[Background Job Queue]
    Queue --> Notify[Personalized Notifications]
    Queue --> Export[CSV Uploads and Structured Exports]
    API --> Discovery
    API --> Queue
```

## ContextEngine — Document-Based RAG Service

- **Status:** Proposed
- **Tech Stack:** Python, FastAPI, Qdrant/Pinecone, Embeddings, Vector Databases, LLM APIs

### Overview

A Retrieval-Augmented Generation service designed to answer questions using information retrieved from user-provided documents.

### Key Features

- PDF and DOCX document ingestion.
- Text extraction and chunking.
- Embedding generation.
- Vector database indexing.
- Semantic similarity search.
- Context retrieval.
- Source-grounded LLM response generation.

### Architecture

High-level proposed architecture.

```mermaid
flowchart LR
    Docs[PDF / DOCX Documents] --> Ingest[Ingestion and Text Extraction]
    Ingest --> Chunk[Chunking]
    Chunk --> Embed[Embedding Generation]
    Embed --> Store[(Qdrant / Pinecone)]
    Question[User Question] --> API[FastAPI Service]
    API --> QueryEmbed[Query Embedding]
    QueryEmbed --> Search[Semantic Similarity Search]
    Store --> Search
    Search --> Context[Context Retrieval]
    Context --> LLM[LLM APIs]
    LLM --> Answer[Source-Grounded Answer]
    API --> Answer
```

## ModelGateway — Multi-Provider LLM Gateway

- **Status:** Proposed
- **Tech Stack:** Python, FastAPI, OpenAI, Anthropic, Grok, Redis, PostgreSQL

### Overview

A unified API gateway designed to streamline access to multiple LLM providers through a standardized backend interface.

### Key Features

- Unified LLM API.
- Intelligent model routing.
- Provider selection and automatic fallback.
- Response normalization.
- Token usage tracking.
- Cost monitoring.
- Response caching.
- Rate limiting.
- Structured logging and API metrics.

### Architecture

High-level proposed architecture.

```mermaid
flowchart LR
    Client[Client Application] --> API[FastAPI Gateway]
    API --> Router[Model Routing and Selection]
    Router --> OpenAI[OpenAI]
    Router --> Anthropic[Anthropic]
    Router --> Grok[Grok]
    Router --> Normalize[Response Normalization]
    Normalize --> Client
    API --> Redis[(Redis: Cache and Rate Limiting)]
    API --> DB[(PostgreSQL: Usage, Cost and Metrics)]
    API --> Logs[Structured Logging and API Metrics]
    Logs --> DB
```
