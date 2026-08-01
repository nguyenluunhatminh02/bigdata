# Security Policy

## Supported Versions

| Version | Supported          |
|---------|--------------------|
| 1.x     | :white_check_mark: |

## Reporting a Vulnerability

If you discover a security vulnerability in this project, please report it by emailing the project maintainers. **Do not** open a public GitHub issue for security vulnerabilities.

We will acknowledge receipt within 48 hours and provide an estimated timeline for a fix. We ask that you allow us a reasonable window to address the issue before disclosing it publicly.

## Security Practices

### API Key Protection
- All API keys (YouTube Data API, NewsAPI, Reddit OAuth) are loaded from the `.env` file at runtime via `os.getenv()`.
- The `require_env()` function in `src/producers/base_producer.py` validates that required environment variables are set before the producer starts, providing an early failure with a clear error message.
- The `.env` file is listed in `.gitignore` and must never be committed to version control.
- A `.env.example` file is provided with placeholder values for reference; it uses dummy values that are explicitly allowlisted in `.gitleaks.toml`.

### Credential Validation
- **Reddit Producer**: Uses `require_env("REDDIT_CLIENT_ID", "REDDIT_CLIENT_SECRET")` -- both must be set or the process exits with a diagnostic message.
- **YouTube Producer**: Uses `require_env("YOUTUBE_API_KEY")` -- the key must be set or the process exits.
- **NewsAPI Producer**: Uses `require_env("NEWSAPI_KEY")` -- the key must be set or the process exits.
- **Data Bot**: All API keys are optional; collectors are started only when the corresponding environment variable is non-empty. Each collector checks for the key again before making API calls.

### Secrets Detection
- The project ships with a `.gitleaks.toml` configuration for scanning commits and workspaces for accidentally committed secrets.
- Gitleaks can be run locally via `docker/security-scan.sh`.

### Data Handling
- The Sentiment140 dataset is a public Kaggle dataset (1.6M tweets) with no sensitive or personally identifying information beyond public Twitter usernames.
- All processed data is stored in Elasticsearch within the internal Docker network; it is not exposed to the public internet unless explicitly configured.
- No passwords, authentication tokens, or session secrets are stored in the application code.
