# Campus AI Library

[简体中文](README.md) · [Architecture](docs/architecture.md) · [Development and tests](docs/development.md)

Campus AI Library is a self-hosted platform for organizing and reading university study materials. Students can find course resources, read PDFs in the browser, save favorites, and keep private notes. A review workflow lets campus maintainers check uploaded material before students can access it.

## Features

| Area | What is implemented |
| --- | --- |
| Catalog | Schools, departments, majors, courses, and configurable resource types |
| Uploads | Private object storage, duplicate detection, background text extraction and OCR, and staff review |
| Discovery and reading | Full-text search and filters, stars, a PDF.js reader, private annotations, and page links |
| AI tools | Encrypted user-supplied provider credentials, streamed reading assistance, and research answers with validated source references |
| Administration | Roles, permissions, review and processing queues, and audit records |
| Optional tips | A sandbox order and webhook workflow with payments disabled by default |

The stack uses Next.js, TypeScript, Tailwind CSS, and PDF.js for the web app. FastAPI, SQLAlchemy, Alembic, PostgreSQL with pgvector, Redis, MinIO, and a background worker handle the backend. Docker Compose defines the local services.

## Run locally

Install Git, Python 3, and Docker with Compose v2. From the repository root, run:

```sh
python scripts/setup_env.py
docker compose up -d --build
docker compose run --rm migrate python -m app.bootstrap --email owner@example.edu --name OWNER
```

The first command creates `.env` with randomly generated local secrets. The owner command prompts for a password. Open <http://localhost:3000> and sign in as the owner.

1. Create a school and course in the catalog. Create departments and majors as needed.
2. In user management, grant `document.upload` to a user who will upload materials.
3. Upload a PDF that you have permission to share. Let the worker process it, then review and publish it with an authorized account.
4. Search the catalog, open the PDF, and try adding a private note. Full-text search and reading work without an AI key.

Configure AI from the account's AI settings when needed. The owner controls which provider hosts the installation can contact. Semantic retrieval requires a separately downloaded embedding model. The [provider guide](docs/ai-byok.md) and [deployment guide](docs/deployment.md) describe setup and how document excerpts can be sent to the configured provider.

## Development and roadmap

The [development guide](docs/development.md) covers Python 3.12, Node.js 24, isolated test services, and lint and build commands. See [Architecture](docs/architecture.md) for service boundaries and [V1 status](docs/v1-report.md) for known gaps and historical test results.

- Expand clean-environment integration checks and add example resources that can be redistributed.
- Validate streaming, cancellation, and citation navigation with more model providers.
- Improve keyboard and mobile reading and evaluate account recovery for self-hosted deployments.

The code uses the [MIT License](LICENSE). Third-party dependencies, models, and uploaded study materials carry their own licenses.

## Grok integration plan

Campus AI Library already supports configurable OpenAI-compatible chat providers. Grok is the first provider planned for integration testing. The existing OpenAI-compatible provider settings are the starting point; this release has not made a live Grok API call. The first tests will use shareable sample PDFs to check streaming, cancellation, and whether answers cite the correct pages. [Grok API documentation](https://docs.grok.com/developers/rest-api-reference/inference/chat-completions).
