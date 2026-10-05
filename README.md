# ExpertAgent — ELEC5623 Group 5

ExpertAgent is a multi-expert knowledge assistant with a React/Vite frontend, a FastAPI backend, PostgreSQL with pgvector, and Redis. Docker Compose runs the complete local stack, and the Makefile provides short development commands.

## What is implemented

- Email-based registration and login
- Non-unique usernames used as display names
- Passwords with at least 8 characters, including uppercase, lowercase, and a number
- Gmail SMTP verification using a 6-digit code
- Password reset using a 6-digit code
- Argon2 password hashing and JWT sessions stored in HttpOnly cookies
- Landing, authentication, and signed-in home interfaces
- User-owned project creation, listing, opening, pinning, renaming, and deletion

Authentication and projects are connected to PostgreSQL. Source uploads, chat history, search, collections, and archive actions are currently interface placeholders and are not persisted yet.

## Project structure

```text
ELEC5623-gruop5/
|-- .devcontainer/          # Optional reproducible VS Code environment
|-- backend/
|   |-- app/
|   |   |-- auth.py         # Passwords, JWTs, and verification codes
|   |   |-- database.py     # PostgreSQL access and startup migration
|   |   |-- email_service.py# Gmail SMTP client
|   |   `-- main.py         # FastAPI routes and application entry point
|   |-- database/init.sql   # Initial PostgreSQL/pgvector schema
|   |-- Dockerfile
|   `-- requirements.txt
|-- frontend/
|   |-- src/                # React application and styles
|   |-- Dockerfile
|   |-- package.json
|   |-- package-lock.json
|   `-- vite.config.ts
|-- .env.example            # Safe configuration template
|-- compose.yaml            # Complete local service stack
|-- Makefile                # Development commands
`-- README.md
```

## Prerequisites

Choose either workflow below.

### Option A: Dev Container (recommended for VS Code)

Install Docker Desktop, Visual Studio Code, and the VS Code **Dev Containers** extension. Open the repository in VS Code and select **Dev Containers: Reopen in Container**.

The container installs GNU Make, Node.js/npm, Python, backend packages, and frontend packages. You do not need to install those tools on the host computer.

### Option B: Docker only (works with any editor)

Install Docker Desktop. Make, Node.js, npm, Python, and VS Code are not required on the host. Use the `docker compose` commands shown below instead of Make.

Docker Desktop (or an equivalent Docker Engine with Compose) must be running for both workflows.

## First-time configuration

Create a private `.env` file from the committed template.

Inside the Dev Container or on macOS/Linux:

```bash
make init
```

Without Make on Windows PowerShell:

```powershell
Copy-Item .env.example .env
```

Then edit `.env`. At minimum, replace `AUTH_SECRET_KEY` with a long random value and configure Gmail SMTP if registration and password reset emails are required:

```dotenv
AUTH_SECRET_KEY=replace-with-a-long-random-secret
AUTH_COOKIE_SECURE=false

SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USE_TLS=true
SMTP_USERNAME=your-account@gmail.com
SMTP_PASSWORD=your-16-character-google-app-password
SMTP_FROM=your-account@gmail.com
```

For Gmail, enable 2-Step Verification and create a Google App Password. Do not use the normal Google account password. Never commit `.env`; it is excluded by `.gitignore`.

`AUTH_COOKIE_SECURE=false` is correct for local HTTP development. Use HTTPS and set it to `true` for production.

## Run and stop

With Make inside the Dev Container, or on a host that has Make:

```bash
make run
make stop
```

With Docker only:

```bash
docker compose up --detach --build
docker compose down --remove-orphans
```

Open:

- Frontend: http://localhost:5173
- Backend API: http://localhost:8000
- Swagger documentation: http://localhost:8000/docs
- Health check: http://localhost:8000/api/health
- File storage console (RustFS): http://localhost:9001/rustfs/console/ (sign in with `S3_ACCESS_KEY` and `S3_SECRET_KEY` from `.env`)

The database, tables, pgvector extension, Redis storage, and the file-storage bucket are created automatically on the first start. Each developer normally gets independent local Docker volumes and does not need to create a database manually. Sharing the same `.env` values does not share database contents; a shared remote database would require a reachable remote `DATABASE_URL` and separate deployment configuration.

`make stop` keeps PostgreSQL, Redis, and uploaded-document volumes. It does not delete local application data.

## Authentication flow

1. Select **Create account** and enter a username, email, and valid password.
2. Enter the 6-digit code sent by Gmail. It expires after 15 minutes and is single-use.
3. Sign in with email and password.
4. **Forgot password?** sends another 6-digit, single-use code for resetting the password.

Relevant endpoints:

```text
POST /api/auth/register
POST /api/auth/verify-email
POST /api/auth/login
GET  /api/auth/me
POST /api/auth/logout
POST /api/auth/forgot-password
POST /api/auth/reset-password
GET  /api/projects
POST /api/projects
GET  /api/projects/{project_id}
PATCH /api/projects/{project_id}
DELETE /api/projects/{project_id}
```

To verify Gmail authentication without sending an email after the services start:

```bash
make smtp-check
```

## Uploads

Each file can be at most 50 MB. The browser refuses larger files before sending them, and the backend refuses larger requests before reading their body.

Uploaded files are kept in RustFS. If it can't be reached, uploads and downloads fail with an error that names the storage address, and the backend waits 15 seconds before it tries to connect again. Nothing is written to the backend's disk instead. To keep files on the backend's disk on purpose, for example when running without RustFS, set `STORAGE_BACKEND=local` in `.env`. Files then go to `/app/uploads` in Docker, or `backend/uploads` with `make dev-backend`. `GET /api/health` reports whether storage is reachable.

Files are processed inside the backend process. If the backend stops while a file is being processed (for example `make stop`, a container restart or a crash), that file is marked failed on the next start. **Retry** on the file card, or in the file's detail view, processes it again from the stored original (`POST /api/projects/{project_id}/documents/{document_id}/retry`). Only failed files can be retried. A code change that reloads the backend waits for running processing to finish before it restarts.

## File pre-processing

Uploads are converted to Markdown before chunking. PDF, Word (`.doc`, `.docx`), PowerPoint (`.ppt`, `.pptx`) and Excel (`.xls`, `.xlsx`) files go through [Docling](https://github.com/docling-project/docling-serve), which runs as a separate service. The older `.doc`, `.ppt` and `.xls` formats are first converted to the newer ones with LibreOffice, which is installed in the backend image. Markdown and plain text are tidied by the configured chat model. Each user can choose a different tool per file type under **Settings → Pre-processing**.

Point the backend at a Docling service with `DOCLING_SERVE_URL` in `.env`. [docs/preprocessing.md](docs/preprocessing.md) explains how it works and how to add another tool such as MinerU.

## Tests

```bash
make test
```

The backend suite runs inside the backend container with pytest. It creates and
drops a throwaway `elec5623_test` database on the same PostgreSQL server and
stores uploads in a separate `knowledge-hub-test` bucket and a temporary folder
that are deleted afterwards, so it never touches development data. The storage
service has to be running: without it, tests that upload files fail with a
"File storage … isn't reachable" error. Gmail SMTP is replaced by an in-memory
mailbox that the tests read verification codes from. Test dependencies live in
`backend/requirements-dev.txt` and are installed into the running container, so
the production image stays unchanged and no rebuild is needed.

The frontend suite runs on the host with Vitest, React Testing Library and jsdom.
Run `make setup` once first so the packages exist outside the container.

## Useful Make commands

```text
make help            Show all commands
make init            Create .env if it does not exist
make setup           Install frontend packages for host-side editor checking
make run             Build when needed and start all services
make up              Start without forcing a build
make stop            Stop containers while preserving data
make rebuild         Rebuild images and start all services
make ps              Show service status
make logs            Follow all service logs
make logs-backend    Follow backend logs
make logs-frontend   Follow frontend logs
make test            Run the backend and frontend test suites
make test-backend    Run the backend tests only
make test-frontend   Run the frontend tests only
make health          Check PostgreSQL, Redis, and backend health
make smtp-check      Check Gmail SMTP authentication
make db              Open PostgreSQL psql
make redis           Open Redis CLI
make config          Print and validate the Compose configuration
make clean           Remove containers and local images, but keep volumes
```

Backend Python files and frontend source files are mounted into their development containers, so source changes reload automatically. Rebuild after changing a Dockerfile, `backend/requirements.txt`, `frontend/package.json`, or `frontend/package-lock.json`.

> The repository directory currently uses the historical spelling `ELEC5623-gruop5`. Renaming it is optional, but any IDE and script paths must be updated consistently.
