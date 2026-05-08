# PriceSense AI

> Intelligent Competitive Pricing System for E-Commerce

**Status:** Active development — Phase 4 (partial complete)
**Last updated:** 2026-05-08

---

## Overview

PriceSense AI is a web-based pricing intelligence platform for e-commerce sellers. It autonomously crawls merchant storefronts, discovers competitor URLs via search, scrapes live prices on a schedule, and surfaces AI-driven repricing recommendations through a React dashboard.

The system supports both Shopify merchants (via OAuth) and non-Shopify sellers (JWT auth + manual entry). It is fully Dockerised locally and deployed to AWS ECS Fargate in production.

**Target platform:** Shopify App Store (public app). All architecture decisions support both Shopify and non-Shopify users equally.

---

## Tech Stack

| Layer | Technology | Version |
|---|---|---|
| Backend | Python, FastAPI | 3.11, 0.111 |
| Database | PostgreSQL | 15 |
| ORM / Migrations | SQLAlchemy 2.0, Alembic | 2.0, 1.13.1 |
| Auth | JWT (python-jose), bcrypt | direct bcrypt 4.0.1 |
| Scraping | httpx, Playwright, BeautifulSoup4 | 0.27.0, 1.44.0, 4.12.3 |
| XML Parsing | lxml | 5.2.1 |
| Scheduling | APScheduler | 3.10 |
| ML Engine | scikit-learn, pandas, numpy | latest |
| Frontend | React, Vite, Tailwind CSS, Chart.js | — |
| DevOps | Docker, docker-compose | — |
| Cloud | AWS ECS Fargate, RDS, ALB, ECR, Secrets Manager | ap-south-2 |
| Shopify | OAuth 2.0, Admin API | read_products, write_products |
| Competitor Discovery | Serper.dev API | gl=uk |

---

## Getting Started (Local)

### Prerequisites
- Docker Desktop (with WSL2 on Windows)
- Git
- AWS CLI (for production deploys only)

### 1. Clone and configure

```bash
git clone https://github.com/MohammedRazee/PriceSense.git
cd PriceSense
cp .env.example .env
```

Edit `.env` and set:
- `POSTGRES_PASSWORD` — any secure string
- `SECRET_KEY` — long random string (JWT signing key)
- `SERPER_API_KEY` — from serper.dev
- `SHOPIFY_API_KEY` / `SHOPIFY_API_SECRET` — from Shopify Partners dashboard
- `APP_URL` — your ngrok HTTPS URL (required for Shopify OAuth)

### 2. Start the application

```powershell
docker-compose up --build
```

| Container | Port | Purpose |
|---|---|---|
| `pricesense_db` | 5432 | PostgreSQL 15 |
| `pricesense_api` | 8000 | FastAPI backend |
| `pricesense_frontend` | 5173 | React + Vite dev server |

- API docs: http://localhost:8000/docs
- Frontend: http://localhost:5173

**Local test credentials:**
- Email: `user@example.com`
- Password: `userpass`

### 3. Common Docker commands

```powershell
# Backend code changes only
docker-compose up --build api

# After dependency or Dockerfile changes
docker-compose down && docker-compose up --build

# Wipe DB and start fresh
docker-compose down -v && docker-compose up --build
```

### Shopify OAuth (local)

Shopify OAuth requires a publicly reachable HTTPS URL. Use ngrok:

```powershell
docker-compose up
ngrok http 5173 --request-header-add "ngrok-skip-browser-warning:true"
```

After starting ngrok:
1. Copy the new HTTPS URL (e.g. `https://abc123.ngrok-free.app`)
2. Update `APP_URL` in `.env`
3. Update App URL and Redirect URL in Shopify Partners → Apps → PriceSense AI → Configuration
4. `docker-compose up --build api`

---

## Project Structure

```
pricesense/
├── docker-compose.yml
├── .env / .env.example
├── backend/
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── alembic.ini
│   ├── alembic/versions/          # 0001 → 0004f migration chain
│   └── app/
│       ├── main.py                # FastAPI entry point; runs alembic upgrade head on start
│       ├── scheduler.py           # APScheduler — periodic price scraping
│       ├── api/endpoints/
│       │   ├── auth.py            # JWT register/login/me
│       │   ├── auth_shopify.py    # Shopify OAuth flow
│       │   ├── products.py        # CRUD + /discover endpoint
│       │   ├── competitors.py     # Add competitor + auto platform detection
│       │   ├── price_logs.py      # Price history
│       │   ├── analytics.py       # AI suggested price
│       │   ├── sites.py           # TrackedSite CRUD + pipeline trigger
│       │   ├── discovery.py       # T2 competitor discovery
│       │   ├── pipeline.py        # Full T1→T2→T3 pipeline
│       │   └── shopify.py         # Shopify product sync
│       ├── models/                # SQLAlchemy ORM models
│       ├── schemas/               # Pydantic request/response schemas
│       └── services/
│           ├── site_crawler.py    # T1 — sitemap-first BFS crawler
│           ├── competitor_discovery.py  # T2 — Serper.dev discovery
│           ├── scraper.py         # T3 — CSS selector price scraping
│           ├── scrape_utils.py    # Selector discovery + noise filters
│           ├── analytics.py       # Trend detection + price recommendations
│           ├── shopify_sync.py    # Shopify Admin API sync
│           └── site_modules/      # Platform-specific scrapers (Amazon, Flipkart)
└── frontend/
    └── src/
        ├── pages/
        │   ├── Dashboard.jsx      # Store cards grid
        │   ├── StoreDetail.jsx    # Product grid per store + category filter
        │   ├── ProductDetail.jsx  # Competitor management + AI recommendation
        │   ├── CompetitorDetail.jsx
        │   └── Sites.jsx          # Crawler UI (power-user)
        ├── api/                   # API client modules
        └── context/AuthContext.jsx
```

---

## Pipeline Architecture (T1 → T2 → T3)

**T1 — Site Crawler** (`site_crawler.py`)
Sitemap-first strategy: tries `/sitemap.xml` (handles both sitemapindex and flat urlset formats), falls back to BFS httpx crawl. Extracts product names, prices, images, and breadcrumb categories. Auto-promotes all discovered products to the `Product` table.
Caps: `MAX_PRODUCTS=50`, `MAX_PAGES=30`, `MAX_SITEMAP_PRODUCT_URLS=200`.

**T2 — Competitor Discovery** (`competitor_discovery.py`)
Queries Serper.dev (`gl=uk`) for each product name. Returns top 3 competitor URLs per product. Filters foreign TLDs and non-product paths.

**T3 — Price Scraping** (`scraper.py`)
Runs `discover_selector()` per competitor URL (two strategies: GBP heuristic matching + price-hint digit matching). Saves `css_selector` on success. Uses httpx for known platforms (Amazon, Flipkart) and Playwright for JS-rendered pages. Runs on APScheduler interval defined by `SCRAPE_INTERVAL_MINUTES`.

---

## API Reference

### Auth
| Method | Endpoint | Description |
|---|---|---|
| POST | `/api/v1/auth/register` | Register (JSON: email, password, full_name) |
| POST | `/api/v1/auth/login` | Login (form: username, password) → JWT |
| GET | `/api/v1/auth/me` | Current user |
| GET | `/api/v1/auth/shopify` | Begin Shopify OAuth |
| GET | `/api/v1/auth/shopify/callback` | Shopify OAuth callback |

### Products
| Method | Endpoint | Description |
|---|---|---|
| GET/POST | `/api/v1/products/` | List / create products |
| GET | `/api/v1/products/tags` | Tags for current user's products |
| GET | `/api/v1/products/?tag=X` | Filter by tag |
| PATCH/DELETE | `/api/v1/products/{id}` | Update / delete |
| POST | `/api/v1/products/{id}/discover` | Trigger T2 discovery for one product (202 async) |

### Competitors
| Method | Endpoint | Description |
|---|---|---|
| POST | `/api/v1/competitors/` | Add competitor URL (price_hint triggers latch) |
| GET | `/api/v1/competitors/product/{product_id}` | List competitors for product |
| PATCH/DELETE | `/api/v1/competitors/{id}` | Update / delete |

### Sites & Pipeline
| Method | Endpoint | Description |
|---|---|---|
| GET/POST | `/api/v1/sites/` | List / create tracked sites |
| POST | `/api/v1/sites/{id}/run-pipeline` | Kick off full T1→T2→T3 pipeline |
| GET | `/api/v1/sites/{id}/pipeline-status` | Poll pipeline progress |

### Analytics & Scraping
| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/v1/analytics/products/{id}/suggested-price` | AI suggested price |
| GET | `/api/v1/price-logs/competitor/{id}` | Price history |
| POST | `/api/v1/scrape/` | On-demand scrape |

### Shopify
| Method | Endpoint | Description |
|---|---|---|
| POST | `/api/v1/shopify/sync` | Pull products from Shopify + trigger T2→T3 |
| GET | `/api/v1/shopify/products` | List synced Shopify products |

---

## Frontend Routes

| Path | Page | Description |
|---|---|---|
| `/` | Dashboard | Store cards; Add store |
| `/stores/:siteId` | StoreDetail | Product grid for a store; category filter; Add product |
| `/products/:id` | ProductDetail | Competitor list; AI recommendation; Find/Add competitors |
| `/competitors/:id` | CompetitorDetail | Price history chart |
| `/sites` | Sites | Crawler UI; Shopify sync banner |

---

## Database Migrations

Alembic runs automatically on container start (`alembic upgrade head` in `main.py`).

Migration chain: `0001_initial → 0002_shopify_user_fields → 0003_shopify_products → 0004_tags → 0004b_discovered_product_tags_raw → 0004c_product_site_id → 0004d_discovered_product_created_at → 0004e_competitors_updated_at → 0004f_tracked_site_url_nullable`

Current head: `0004f`

---

## AWS Production

**Region:** `ap-south-2` (Hyderabad)

| URL | Purpose |
|---|---|
| `http://pricesense-alb-1732027809.ap-south-2.elb.amazonaws.com` | Frontend |
| `http://pricesense-alb-1732027809.ap-south-2.elb.amazonaws.com/docs` | API Swagger UI |
| `http://pricesense-alb-1732027809.ap-south-2.elb.amazonaws.com/api/v1/...` | API |

> Production runs HTTP only. Shopify OAuth requires HTTPS — a custom domain + ACM certificate on the ALB is needed for production Shopify use.

### Deploy workflow

```powershell
# Authenticate to ECR
aws ecr get-login-password --region ap-south-2 | docker login --username AWS --password-stdin 893097419734.dkr.ecr.ap-south-2.amazonaws.com

# Deploy API
docker build --no-cache -t pricesense-api ./backend
docker tag pricesense-api:latest 893097419734.dkr.ecr.ap-south-2.amazonaws.com/pricesense-api:latest
docker push 893097419734.dkr.ecr.ap-south-2.amazonaws.com/pricesense-api:latest
aws ecs update-service --cluster pricesense --service pricesense-api --force-new-deployment --region ap-south-2

# Deploy frontend
docker build --no-cache -t pricesense-frontend ./frontend
docker tag pricesense-frontend:latest 893097419734.dkr.ecr.ap-south-2.amazonaws.com/pricesense-frontend:latest
docker push 893097419734.dkr.ecr.ap-south-2.amazonaws.com/pricesense-frontend:latest
aws ecs update-service --cluster pricesense --service pricesense-frontend --force-new-deployment --region ap-south-2

# Check deployment status
aws ecs describe-services --cluster pricesense --services pricesense-api pricesense-frontend --query "services[*].[serviceName,runningCount,deployments[0].rolloutState]" --output table --region ap-south-2
```

Secrets are stored in AWS Secrets Manager (`ap-south-2`): `pricesense/database-url`, `pricesense/secret-key`, `pricesense/serper-api-key`, `pricesense/shopify-api-key`, `pricesense/shopify-api-secret`.

---

## Development Roadmap

- [x] **Phase 1** — Foundation: DB schema, auth, product/competitor CRUD APIs
- [x] **Phase 2** — Infrastructure: AWS ECS + RDS + ALB, Docker containerisation
- [x] **Phase 3** — Shopify OAuth, product sync, tags, pipeline automation
- [x] **Phase 4** (partial) — Sitemap crawler, store-first dashboard, manual competitor add with price latch, category tags, bug fixes
- [ ] **Phase 5** — E2E testing, email alerts, CI/CD, custom domain + HTTPS, Shopify Billing API

---

## Known Limitations

| Issue | Notes |
|---|---|
| Amazon scraping returns INR prices | Container IP is Indian; Amazon localises by server IP. Requires a UK residential proxy to fix. |
| JS-rendered sites return 0 products from BFS | httpx cannot execute JavaScript. Sitemap strategy works when a sitemap exists. |
| Selector latch Strategy 2 can match wrong elements | Digit substring matching (e.g. ISBN numbers containing price digits). User is warned via latch-failed UI. |
| `scraper.py` hardcodes `currency="GBP"` | Legacy decision — will need updating for global launch. |
| Production Shopify OAuth blocked | Requires custom domain + ACM cert on ALB. |

---

## Security Notes

- Never commit `.env` — gitignored
- Rotate `SECRET_KEY` before any public deployment
- All routes are user-scoped — users only access their own data
- CORS is permissive in development — restrict in production
- Shopify sync endpoints are guarded — JWT-only users receive 403
