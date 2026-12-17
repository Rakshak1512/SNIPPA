# SNIPPA

Instant, zero-login ephemeral online pads for notes, images, and files — with live sync, client-side compression, optional Argon2 password protection, and mandatory 24-hour auto-deletion.

---

## Architecture & Folder Structure

```
.
├── .gitignore
├── README.md
├── supabase/
│   ├── schema.sql              # Tables, indexes, triggers, RLS, private bucket, pg_cron job
│   └── seed_verify.sql         # Post-setup verification queries
├── backend/                    # Service 1: FastAPI API & WebSocket server
│   ├── .env.example            # Backend-only environment template
│   ├── Dockerfile
│   ├── pyproject.toml          # Dependencies, Vercel FastAPI entrypoint, pytest config
│   ├── requirements.txt
│   ├── requirements-dev.txt
│   ├── app/
│   │   ├── main.py             # FastAPI app, CORS, security headers
│   │   ├── config.py           # Environment settings
│   │   ├── database.py         # Supabase Postgres repository
│   │   ├── dependencies.py     # Auth & repo/storage injection
│   │   ├── models.py           # Pydantic schemas
│   │   ├── rate_limit.py       # Sliding-window IP rate limiter
│   │   ├── security.py         # Argon2id, HMAC tokens, validation, sanitization
│   │   ├── routers/
│   │   │   ├── health.py       # GET /health
│   │   │   ├── pads.py         # Pad CRUD, optimistic locking, Argon2 auth, WebSocket
│   │   │   ├── files.py        # Upload, paginated list, signed download, delete
│   │   │   └── internal.py     # Protected POST /api/internal/cleanup for pg_cron
│   │   └── services/
│   │       ├── compression.py  # Bounded gzip verification & SHA-256 integrity
│   │       ├── storage.py      # Private Supabase Storage operations + retries
│   │       ├── cleanup.py      # 24h expiry purge, retry queue, orphan removal
│   │       └── realtime.py     # WebSocket hub for live multi-device sync
│   └── tests/                  # Pytest suite (saving, auth, compression, expiry, WebSocket)
└── frontend/                   # Service 2: React (Vite) dark-mode web app
    ├── .env.example            # Frontend-only environment template
    ├── index.html
    ├── package.json
    ├── vercel.json             # SPA rewrites, immutable asset caching, security headers
    ├── vite.config.js          # Code splitting & Vitest config
    └── src/
        ├── App.jsx             # Lazy-loaded routes & shell
        ├── styles/             # Dark-mode tokens & responsive CSS
        ├── hooks/              # Countdown, online status, real-time WebSocket sync
        ├── utils/              # API/XHR client, WebP/GIF/EXIF/gzip compression, formatting
        ├── components/         # Header (Back button), modals, dropzone, paginated file list
        └── pages/              # HomePage, PadPage, NotFoundPage
```

---

## Core Guarantees

- **Instant Pads & Live Sync**: Visiting `/<name>` opens or creates the pad immediately. Text debounces every 600ms and syncs over WebSocket (with polling fallback). Optimistic version checks (`409 Conflict`) prevent silent overwrites and let users choose **Load latest**, **Merge both**, or **Keep mine**.
- **Client-Side Compression**:
  - **Images**: Resized to max 2000px and converted to WebP (~80% quality) in-browser, stripping EXIF/location metadata. Keeps the original if WebP is larger (while still stripping JPEG EXIF/XMP/IPTC segments). Animated GIFs are detected and preserved intact.
  - **Other files**: Lossless gzip applied in-browser only when smaller, skipping already-compressed extensions (`zip`, `mp4`, `jpg`, `pdf`, etc.). Downloads always stream back the exact byte-for-byte original file with its original filename.
  - **Limits**: 10 MB per file and 50 MB per pad, enforced on both frontend and backend.
- **Mandatory 24-Hour Expiry**:
  - `expires_at` is set server-side to `created_at + 24 hours`. A database trigger prevents edits from extending `expires_at`.
  - All queries filter `expires_at > now()`, so expired content is never returned even before cleanup runs.
  - Supabase `pg_cron` calls `POST /api/internal/cleanup` every 10 minutes (`*/10 * * * *`), waking sleeping hosts if needed, deleting storage objects first (with retry queue in `pending_storage_deletions`), deleting DB rows, and pruning orphaned bucket objects.
- **Security**:
  - Supabase `service_role` key stays strictly on the backend; RLS denies all `anon`/`authenticated` table and bucket access.
  - Optional pad passwords hashed with Argon2id; tokens are invalidated if the password changes.
  - Uploaded `.html`, `.htm`, `.svg`, `.xml`, and `.js` files are never rendered inline and always download with `Content-Disposition: attachment`, `X-Content-Type-Options: nosniff`, and `Content-Security-Policy: default-src 'none'; sandbox`.

---

## Local Setup

### 1. Supabase Project Setup
1. Create a free project at [supabase.com](https://supabase.com).
2. Open **SQL Editor** and run [`supabase/schema.sql`](supabase/schema.sql).
3. Run [`supabase/migrations/20261217_drive_storage.sql`](supabase/migrations/20261217_drive_storage.sql) to add SNIPPA Drive tables (`folders`, `files`, `text_snippets`, `shared_links`, `file_activity`), user-scoped RLS policies, and the 50 MB `snippa-files` Storage bucket policies.
4. Run [`supabase/seed_verify.sql`](supabase/seed_verify.sql) to confirm all tables, RLS, indexes, the private `snippa-files` bucket, and the `snippa-cleanup-every-10m` cron job exist.
5. From **Project Settings → API**, copy your **Project URL** and **`service_role` secret key**.

### 2. Backend Setup (FastAPI)
```bash
cd backend
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS/Linux:
# source .venv/bin/activate

pip install -r requirements-dev.txt
cp .env.example .env
```

Edit `backend/.env` with your Supabase credentials and generate strong random 32+ byte secrets for `PAD_TOKEN_SECRET` and `CLEANUP_SECRET` (for example with `python -c "import secrets; print(secrets.token_hex(32))"`):

```env
SUPABASE_URL=https://your-project-ref.supabase.co
SUPABASE_SERVICE_ROLE_KEY=your-service-role-key
SUPABASE_STORAGE_BUCKET=snippa-files
PAD_TOKEN_SECRET=your-generated-hex-secret
CLEANUP_SECRET=your-generated-cleanup-secret
FRONTEND_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
ENVIRONMENT=development
```

Start the API server:
```bash
uvicorn app.main:app --reload --port 8000
```

### 3. Frontend Setup (React + Vite)
```bash
cd frontend
npm install
cp .env.example .env
npm run dev
```

Open `http://localhost:5173`.

---

## Running Automated Tests

### Backend Tests (Pytest)
```bash
cd backend
.\.venv\Scripts\pytest.exe -v
```

### Frontend Tests & Production Build (Vitest + Vite)
```bash
cd frontend
npm test
npm run build
```

---

## Free Deployment Guide (Two Services on Vercel + Supabase)

Deploy `backend` and `frontend` as **two separate Vercel projects** from the same GitHub repository:

### 1. Deploy Backend Service on Vercel
1. In [Vercel](https://vercel.com), click **Add New → Project** and import your GitHub repo.
2. Set **Root Directory** to `backend`.
   - [`backend/pyproject.toml`](backend/pyproject.toml) configures `[project] dependencies` and `[tool.vercel] entrypoint = "app.main:app"` for Vercel's native FastAPI runtime automatically.
3. Add the backend environment variables from `backend/.env.example`:
   - `SUPABASE_URL`
   - `SUPABASE_SERVICE_ROLE_KEY`
   - `SUPABASE_STORAGE_BUCKET=snippa-files`
   - `PAD_TOKEN_SECRET` (random 32+ byte hex)
   - `CLEANUP_SECRET` (random 32+ byte hex)
   - `FRONTEND_ORIGINS=https://your-frontend.vercel.app`
   - `ENVIRONMENT=production`
4. Deploy and copy your backend URL (e.g. `https://snippa-api.vercel.app`).

> **Note:** Vercel Serverless functions handle REST API requests cleanly (and the frontend automatically falls back to fast 2.5s live sync polling when WebSockets aren't persistent). For native persistent WebSockets, you can alternatively deploy `backend/` on Render or Fly.io using [`backend/Dockerfile`](backend/Dockerfile).

### 2. Deploy Frontend Service on Vercel
1. In Vercel, click **Add New → Project** and import the same repository again.
2. Set **Root Directory** to `frontend`.
3. Add environment variable:
   - `VITE_API_BASE_URL=https://snippa-api.vercel.app`
4. Deploy. [`frontend/vercel.json`](frontend/vercel.json) configures SPA route rewrites (`/:slug`), immutable caching on `/assets/*`, and security headers.

### 3. Wire Up 10-Minute Cleanup Cron in Supabase
In the Supabase SQL Editor, store your deployed backend cleanup URL and `CLEANUP_SECRET` in Supabase Vault so `pg_cron` can call it every 10 minutes:

```sql
SELECT vault.create_secret('https://snippa-api.vercel.app/api/internal/cleanup', 'snippa_cleanup_url');
SELECT vault.create_secret('your-generated-cleanup-secret', 'snippa_cleanup_secret');
```

You can test the cron trigger anytime with:
```sql
SELECT public.trigger_snippa_cleanup();
```
