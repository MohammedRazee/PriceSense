# PriceSense

AI-powered competitor price monitoring for e-commerce merchants. PriceSense crawls competitor websites, tracks prices over time, and uses machine learning to surface repricing recommendations — all from a single dashboard.

---

## What It Does

1. **Register a site** — point PriceSense at any e-commerce store
2. **Tier 1 — Crawl** — the crawler discovers products via sitemap or BFS page traversal
3. **Tier 2 — Discover** — each discovered product is matched to your catalogue and competitor URLs are found via web search
4. **Tier 3 — Scrape** — prices are extracted from every competitor URL on a configurable schedule
5. **Analyse** — a linear-regression model forecasts each competitor's price trajectory and recommends whether to raise, lower, or hold your price
6. **Shopify** — merchants can install PriceSense as a Shopify app to auto-import their catalogue and trigger the full pipeline on sync

---

## Tech Stack

| Layer | Technology |
|---|---|
| Backend API | FastAPI 0.111 (Python 3.11), Uvicorn |
| Database | PostgreSQL 15, SQLAlchemy 2.0, Alembic |
| Auth | JWT (python-jose), bcrypt |
| Scraping | httpx, Playwright (Chromium), BeautifulSoup4 |
| Scheduler | APScheduler 3.10 (AsyncIOScheduler) |
| ML / Analytics | scikit-learn, pandas, numpy |
| Frontend | React 18, Vite, Tailwind CSS, Chart.js |
| Containers | Docker, docker-compose |
| Cloud (prod) | AWS ECS Fargate, ECR, ALB, Secrets Manager, CloudWatch |

---

## Project Structure

```
PriceSense/
├── .env.example                      # Environment variable template
├── docker-compose.yml                # Local development stack
├── api-task-definition.json          # AWS ECS task definition (API)
├── frontend-task-definition.json     # AWS ECS task definition (frontend)
│
├── backend/
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── alembic/                      # Database migrations
│   └── app/
│       ├── main.py                   # FastAPI app & lifespan hooks
│       ├── scheduler.py              # Background scrape scheduler
│       ├── api/
│       │   ├── router.py
│       │   └── endpoints/
│       │       ├── auth.py           # Register, login, Shopify OAuth
│       │       ├── products.py       # Product CRUD + tag filtering
│       │       ├── competitors.py    # Competitor CRUD + selector discovery
│       │       ├── price_logs.py     # Price history
│       │       ├── sites.py          # Site registration & crawl triggers
│       │       ├── discovery.py      # Tier 2 trigger & status polling
│       │       ├── pipeline.py       # Full T1→T2→T3 orchestration
│       │       ├── analytics.py      # AI price suggestions
│       │       └── shopify.py        # Shopify product sync
│       ├── core/
│       │   ├── config.py             # Settings loaded from .env
│       │   └── security.py           # JWT helpers, password hashing
│       ├── db/
│       │   ├── session.py            # Engine & session factory
│       │   └── init_db.py            # Schema initialisation on boot
│       ├── models/                   # SQLAlchemy ORM models
│       ├── schemas/                  # Pydantic request / response schemas
│       └── services/
│           ├── scraper.py            # Price extraction (httpx + Playwright)
│           ├── site_crawler.py       # Tier 1 BFS / sitemap crawler
│           ├── competitor_discovery.py # Tier 2 search-based discovery
│           ├── analytics.py          # Trend analysis & price forecasting
│           ├── shopify_service.py    # Shopify Admin API client
│           └── site_modules/         # Platform-specific scrapers
│               ├── amazon.py
│               └── flipkart.py
│
└── frontend/
    ├── Dockerfile
    ├── package.json
    ├── vite.config.js                # Proxies /api → backend
    ├── tailwind.config.js
    └── src/
        ├── App.jsx                   # Route definitions
        ├── context/AuthContext.jsx   # JWT storage & auth state
        ├── api/                      # Axios API client modules
        ├── components/               # Shared UI (Modal, Spinner, Layout)
        └── pages/                    # Dashboard, Products, Stores, Competitors
```

---

## Running Locally

### Prerequisites

- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (running)
- Ports **5432**, **8000**, and **5173** free on your machine

### 1. Clone and configure

```bash
git clone https://github.com/your-org/PriceSense.git
cd PriceSense
cp .env.example .env
```

Open `.env` and set at minimum:

```env
POSTGRES_USER=pricesense_user
POSTGRES_PASSWORD=a_secure_password
POSTGRES_DB=pricesense_db
DATABASE_URL=postgresql://pricesense_user:a_secure_password@db:5432/pricesense_db

SECRET_KEY=a_long_random_string_at_least_32_characters
SCRAPE_INTERVAL_MINUTES=60
```

### 2. Start the stack

```bash
docker-compose up --build
```

This starts three containers:

| Container | URL |
|---|---|
| PostgreSQL 15 | `localhost:5432` |
| FastAPI | `http://localhost:8000` — interactive docs at `/docs` |
| React frontend | `http://localhost:5173` |

The database schema is created automatically on first boot.

### 3. Create an account

Open `http://localhost:5173/register`, fill in your details, then log in.

### 4. Tear down

```bash
docker-compose down       # stop containers, keep database volume
docker-compose down -v    # stop containers AND delete database
```

---

## Quick-Start Walkthrough

### Option A — Manual competitor tracking

1. **Create a product** — Dashboard → Products → New Product. Enter the product name and your current selling price.
2. **Add a competitor** — open the product and click *Add Competitor*, then paste the competitor's product URL.
   - Amazon and Flipkart URLs are detected automatically and use fast, dedicated scrapers.
   - For any other site, supply a price hint (the current price shown on the page) and PriceSense will use Playwright to discover the correct CSS selector automatically.
3. **View prices** — the competitor is scraped immediately on creation. The price history chart and AI suggestion appear on the product detail page.

### Option B — Automated pipeline from a site

1. **Register a site** — Dashboard → Add Store → enter any e-commerce store URL.
2. **Run Pipeline** — on the store detail page click *Run Pipeline*. This chains three stages automatically:
   - **Tier 1** — crawls the site (sitemap or BFS) and discovers up to 10 products
   - **Tier 2** — matches discovered products to your catalogue and finds competitor URLs via web search (requires `SERPER_API_KEY`)
   - **Tier 3** — scrapes a live price from every discovered competitor URL
3. **Monitor progress** — the status panel polls every 3 seconds and shows per-stage badges (pending / running / done / failed).

### Option C — Shopify merchants

1. Set `SHOPIFY_API_KEY`, `SHOPIFY_API_SECRET`, and `APP_URL` in `.env`.
2. Install the app from your Shopify Partners dashboard or visit:
   ```
   GET /api/v1/auth/shopify?shop=yourstore.myshopify.com
   ```
3. After OAuth completes, call `POST /api/v1/shopify/sync` — this imports your entire product catalogue and triggers the discovery and scraping pipeline automatically.

---

## Environment Variables

Copy `.env.example` to `.env`. Variables marked **required** must be set before the app starts.

### Database

| Variable | Required | Description |
|---|---|---|
| `POSTGRES_USER` | Yes | PostgreSQL username |
| `POSTGRES_PASSWORD` | Yes | PostgreSQL password |
| `POSTGRES_DB` | Yes | Database name |
| `DATABASE_URL` | Yes | Full connection string — must match the three values above |

### API Security

| Variable | Required | Default | Description |
|---|---|---|---|
| `SECRET_KEY` | Yes | — | Long random string used to sign JWTs. Rotate before going to production. |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | No | `60` | JWT lifetime in minutes |

### Scraping & Scheduler

| Variable | Required | Description |
|---|---|---|
| `SCRAPE_INTERVAL_MINUTES` | Yes | How often the background scheduler re-scrapes all active competitors |
| `ENVIRONMENT` | No | Set to `production` to tighten security defaults |

### Tier 2 — Web Search

| Variable | Required | Description |
|---|---|---|
| `SERPER_API_KEY` | No | [Serper.dev](https://serper.dev) API key. Required for Tier 2 competitor discovery via web search. Without it, the discovery step is skipped. |

### Shopify Integration

| Variable | Required | Description |
|---|---|---|
| `SHOPIFY_API_KEY` | No | App API key from Shopify Partners dashboard |
| `SHOPIFY_API_SECRET` | No | App secret used to validate HMAC signatures on OAuth callbacks |
| `APP_URL` | No | Public base URL of this app (ngrok URL locally; ALB URL in production). Used as the OAuth redirect URI. |

### Proxy (optional — for bot-protected sites)

| Variable | Description |
|---|---|
| `PROXY_URL` | Proxy endpoint, e.g. `http://proxy.example.com:8080` |
| `PROXY_USERNAME` | Proxy auth username |
| `PROXY_PASSWORD` | Proxy auth password |

---

## How the Pipeline Works

```
┌──────────────────────────────────────────────────────────┐
│                      Registered Site                     │
└──────────────────────────┬───────────────────────────────┘
                           │
                  ┌────────▼────────┐
                  │  Tier 1: Crawl  │  sitemap.xml → BFS fallback
                  │  site_crawler   │  discovers up to 10 products
                  └────────┬────────┘
                           │  DiscoveredProduct rows
                  ┌────────▼────────────┐
                  │  Tier 2: Discover   │  name-match against catalogue
                  │  Competitors        │  Serper web search for URLs
                  │  competitor_        │
                  │  discovery          │
                  └────────┬────────────┘
                           │  Competitor rows (URLs)
                  ┌────────▼────────┐
                  │  Tier 3: Scrape │  httpx (Amazon / Flipkart)
                  │  scraper.py     │  Playwright (all other sites)
                  └────────┬────────┘
                           │  PriceLog rows
                  ┌────────▼────────┐
                  │  Analytics      │  linear regression forecast
                  │  analytics.py   │  raise / lower / hold signal
                  └─────────────────┘
```

**Tier 1 — Site Crawler**
- Tries `/sitemap.xml` first (handles sitemapindex and urlset formats)
- Falls back to BFS if there is no sitemap or the site requires JavaScript
- Extracts product name, URL, price, image, and breadcrumb categories
- Capped at 10 products and 15 page fetches per run to prevent runaway crawls

**Tier 2 — Competitor Discovery**
- Matches discovered products to the user's catalogue by name (case-insensitive)
- Uses Serper.dev to search for each matched product and collect competitor URLs
- Creates `Competitor` records linked to the matched product

**Tier 3 — Price Scraper**
- Amazon and Flipkart use dedicated site modules with hardcoded selectors and fast httpx requests
- All other sites use Playwright (full browser rendering) and auto-discover the correct CSS selector
- Selector discovery uses currency/GBP heuristics first, with a price-hint fallback
- An APScheduler job re-scrapes all active competitors on the configured interval

**Analytics**
- Runs linear regression on each competitor's price history (default: last 30 days)
- Classifies trend as **rising**, **falling**, or **stable**
- Computes a volatility score (coefficient of variation, normalised 0–1)
- Forecasts the price 7 days ahead
- Aggregates market floor, ceiling, and average across all competitors
- Recommends **RAISE**, **LOWER**, or **HOLD** relative to `our_price`

---

## API Reference

Full interactive docs are at `http://localhost:8000/docs` when the backend is running.

All endpoints are under `/api/v1`.

### Authentication

| Method | Path | Description |
|---|---|---|
| `POST` | `/auth/register` | Create a new account |
| `POST` | `/auth/login` | Login — returns a Bearer JWT |
| `GET` | `/auth/me` | Get the currently authenticated user |
| `GET` | `/auth/shopify` | Initiate Shopify OAuth (`?shop=store.myshopify.com`) |
| `GET` | `/auth/shopify/callback` | Shopify OAuth callback — validates HMAC, exchanges code for token |

### Products

| Method | Path | Description |
|---|---|---|
| `GET` | `/products/` | List products (optional `?tag=` filter) |
| `POST` | `/products/` | Create a product |
| `GET` | `/products/{id}` | Product detail with competitors and tags |
| `PATCH` | `/products/{id}` | Update product fields |
| `DELETE` | `/products/{id}` | Delete product and all related data |
| `GET` | `/products/tags` | List all tags across the user's products |
| `POST` | `/products/{id}/discover` | Trigger Tier 2 discovery for a single product |

### Competitors

| Method | Path | Description |
|---|---|---|
| `GET` | `/competitors/product/{product_id}` | List competitors for a product |
| `POST` | `/competitors/` | Add a competitor URL (auto-detects platform; discovers CSS selector for generic sites) |
| `GET` | `/competitors/{id}` | Competitor detail |
| `PATCH` | `/competitors/{id}` | Update competitor |
| `DELETE` | `/competitors/{id}` | Remove competitor |

### Price History

| Method | Path | Description |
|---|---|---|
| `GET` | `/price-logs/competitor/{id}` | Price history for a competitor (`?limit=100`) |

### Sites & Pipeline

| Method | Path | Description |
|---|---|---|
| `GET` | `/sites/` | List all registered sites |
| `POST` | `/sites/` | Register a new site |
| `GET` | `/sites/{id}` | Site detail with discovered products |
| `POST` | `/sites/{id}/crawl` | Trigger Tier 1 crawl (async, returns 202) |
| `DELETE` | `/sites/{id}` | Delete site |
| `POST` | `/sites/{id}/discover` | Trigger Tier 2 discovery (async, returns 202) |
| `GET` | `/sites/{id}/discover/status` | Poll discovery progress |
| `POST` | `/sites/{id}/run-pipeline` | Run full T1→T2→T3 pipeline (async, returns 202) |
| `GET` | `/sites/{id}/pipeline-status` | Poll overall pipeline progress |

### Analytics

| Method | Path | Description |
|---|---|---|
| `GET` | `/analytics/products/{id}/suggested-price` | AI price suggestion with per-competitor trend forecasts |

### Shopify

| Method | Path | Description |
|---|---|---|
| `POST` | `/shopify/sync` | Import all products from the merchant's Shopify store and trigger pipeline |
| `GET` | `/shopify/products` | List all synced Shopify products |

---

## Data Model

| Table | Purpose |
|---|---|
| `users` | Accounts — standard email/password or Shopify OAuth |
| `products` | Merchant's own products with current selling price |
| `competitors` | Competitor URLs linked to a product; holds CSS selector or platform key |
| `price_logs` | Time-series of scraped prices per competitor |
| `tracked_sites` | Registered sites with crawl / discovery / pipeline status fields |
| `discovered_products` | Working table populated by Tier 1; cleared on each re-crawl |
| `tags` | Category names parsed from page breadcrumbs |
| `product_tags` | Many-to-many join between products and tags |
| `shopify_products` | Mirror of the merchant's Shopify product catalogue |

---

## Shopify OAuth (local testing)

1. Install [ngrok](https://ngrok.com/) and expose the backend:
   ```bash
   ngrok http 8000
   ```
2. Set `APP_URL=https://your-subdomain.ngrok-free.app` in `.env` and restart the API container.
3. In your Shopify Partners dashboard, set the app URL and allowed redirect URL to the ngrok address.
4. Trigger the install flow:
   ```
   https://your-subdomain.ngrok-free.app/api/v1/auth/shopify?shop=yourstore.myshopify.com
   ```

---

## Deployment (AWS ECS)

The repo includes ECS Fargate task definitions for production deployment.

| Service | CPU | Memory | Image |
|---|---|---|---|
| API | 512 | 1024 MB | `pricesense-api:latest` (ECR) |
| Frontend | 256 | 512 MB | `pricesense-frontend:latest` (ECR) |

- **Region:** `ap-south-2` (Hyderabad)
- **Secrets:** DATABASE_URL, SECRET_KEY, SERPER_API_KEY, and Shopify credentials are injected from AWS Secrets Manager at runtime
- **Logs:** CloudWatch log groups `/ecs/pricesense-api` and `/ecs/pricesense-frontend`
- **Load Balancer:** ALB in front of both services; set `APP_URL` to the ALB DNS name for Shopify OAuth

For production, set `ENVIRONMENT=production` and restrict CORS to your frontend domain.

---

## Security Notes

- Never commit `.env` — it is gitignored
- Rotate `SECRET_KEY` before any production deployment
- CORS is set to `*` in development — restrict to your frontend origin in production
- All data endpoints are user-scoped; users only see their own products, competitors, and sites
- Shopify OAuth callbacks are validated with HMAC-SHA256 using your app secret

---

## License

MIT
