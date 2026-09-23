# Contributing Guide

Thank you for considering contributing to the Big Data Sentiment Analysis Platform. This guide explains how to set up your development environment, follow coding standards, write tests, and submit changes.

---

## Table of Contents

1. [Development Setup](#development-setup)
2. [Code Style](#code-style)
3. [Project Structure](#project-structure)
4. [Testing Guidelines](#testing-guidelines)
5. [Pull Request Workflow](#pull-request-workflow)
6. [Adding a New Data Source Producer](#adding-a-new-data-source-producer)
7. [Adding a New Crawl Command](#adding-a-new-crawl-command)

---

## Development Setup

### Prerequisites

- Python 3.10+ (3.8 minimum)
- Docker Desktop 24+ with Docker Compose v2+
- Git
- Java 8 or 11 (for local Spark testing)
- 8 GB+ RAM recommended

### Clone and Setup

```bash
# Clone the repository
git clone <repo-url> bigdata
cd bigdata

# Create and activate a virtual environment
python -m venv venv
source venv/bin/activate  # Linux/Mac
.\venv\Scripts\Activate   # Windows PowerShell

# Install dependencies
pip install -r requirements.txt

# Install development dependencies
pip install pytest pytest-cov ruff mypy pre-commit

# Install pre-commit hooks
pre-commit install
```

### Environment Configuration

```bash
cp .env.example .env
# Edit .env for your local setup
```

### Running Locally

See [QUICKSTART.md](../QUICKSTART.md) for step-by-step instructions on running the full pipeline.

---

## Code Style

This project uses **ruff** for linting and formatting, and **mypy** for static type checking.

### Linting (ruff)

```bash
# Run linter
ruff check src/ tests/

# Auto-fix issues
ruff check --fix src/ tests/
```

### Formatting (ruff)

```bash
# Format code
ruff format src/ tests/

# Check formatting
ruff format --check src/ tests/
```

### Type Checking (mypy)

```bash
# Run type checker
mypy src/ --strict --ignore-missing-imports
```

### Style Rules

- **Line length**: 100 characters maximum
- **Indentation**: 4 spaces (no tabs)
- **Quotes**: Double quotes for strings (`"`), single quotes for docstring inline code
- **Naming**: `snake_case` for functions/variables, `PascalCase` for classes, `UPPER_CASE` for constants
- **Imports**: Grouped as standard library, third-party, local (each group separated by blank line)
- **Type annotations**: Required for all function signatures (public and private)
- **Docstrings**: Google-style docstrings for all modules, classes, and public functions

### Example

```python
"""Module docstring describing purpose."""

import os
from typing import Optional

from kafka import KafkaProducer


class MyProducer:
    """Producer description.

    Args:
        bootstrap: Kafka bootstrap server address.
        topic: Kafka topic to produce to.
    """

    def __init__(self, bootstrap: str, topic: str) -> None:
        self.bootstrap = bootstrap
        self.topic = topic
        self.producer = self._make_producer()

    def send_message(self, body: str, key: Optional[str] = None) -> bool:
        """Send a message to Kafka.

        Args:
            body: Message body text.
            key: Optional message key.

        Returns:
            True if the message was sent successfully.
        """
        ...
```

---

## Testing Guidelines

### Running Tests

```bash
# Run all tests
pytest tests/ -v

# Run with coverage report
pytest tests/ -v --cov=src/ --cov-report=term-missing

# Run specific test file
pytest tests/test_base_producer.py -v

# Run specific test class
pytest tests/test_base_producer.py::TestStatsTracker -v

# Run with HTML coverage report
pytest tests/ -v --cov=src/ --cov-report=html
# Open htmlcov/index.html in browser
```

### Test Structure

Tests are in the `tests/` directory, mirroring the `src/` structure:

```
tests/
├── __init__.py
├── test_base_producer.py   # Tests for base_producer module
├── test_producers.py       # Integration tests for all producers
└── test_crawler.py         # Tests for crawler module
```

### Writing Tests

- Use `pytest` as the test framework
- Name test files `test_<module>.py`
- Name test classes `Test<ClassName>`
- Name test functions `test_<behavior>`
- Use fixtures for common setup
- Mock external dependencies (Kafka, HTTP APIs, Reddit)
- Test both success and failure paths

### Test Coverage Targets

| Module | Current Coverage | Target |
|---|---|---|
| `base_producer` | 90%+ | 95% |
| `simulated_producer` | 85%+ | 90% |
| `reddit_producer` | 80%+ | 85% |
| Other producers | 70%+ | 80% |
| `crawler` | 80%+ | 85% |
| Dashboard | N/A | 60% (target) |

---

## Pull Request Workflow

### Branch Naming

```
feature/<short-description>    # New features
fix/<short-description>         # Bug fixes
docs/<short-description>        # Documentation changes
refactor/<short-description>    # Code refactoring
test/<short-description>        # Test additions or changes
```

### Commit Messages

Follow conventional commits:

```
<type>(<scope>): <description>

[optional body]
```

Types: `feat`, `fix`, `docs`, `style`, `refactor`, `test`, `chore`

Examples:
```
feat(producer): add TikTok data source producer
fix(spark): handle null timestamp in VADER UDF
docs(api): update WebSocket endpoint documentation
test(base_producer): add StatsTracker edge cases
```

### PR Process

1. **Create a branch** from `main` with a descriptive name
2. **Make your changes**, following code style and testing guidelines
3. **Run tests** locally: `pytest tests/ -v`
4. **Run linter**: `ruff check src/ tests/`
5. **Run type checker**: `mypy src/ --ignore-missing-imports`
6. **Push your branch** and open a Pull Request
7. **Fill out the PR template** with:
   - What the change does
   - Why it's needed
   - How it was tested
   - Any breaking changes
8. **Request review** from a maintainer
9. **Address review feedback** with additional commits
10. **Squash merge** when approved

### PR Checklist

- [ ] Code follows style guidelines (ruff, mypy)
- [ ] Tests added/updated and pass
- [ ] Documentation updated (docstrings, docs/)
- [ ] No sensitive data (API keys, credentials) committed
- [ ] Commit messages follow conventional commits
- [ ] Branch is up to date with `main`

---

## Adding a New Data Source Producer

The producer framework is designed to make adding new data sources straightforward. Follow this template:

### Step 1: Create the Producer File

Create `src/producers/<source>_producer.py`:

```python
"""
<Source> Producer — streams data from <source> to Kafka.

Environment:
  KAFKA_SERVERS      — default: localhost:9092
  KAFKA_TOPIC        — default: social-media-topic
  POLL_INTERVAL      — seconds between polls (default: 60)
  <SOURCE>_API_KEY   — API key for authentication
"""

import os
import time

from base_producer import (
    StatsTracker,
    get_logger,
    install_shutdown_hook,
    make_producer,
    require_env,
    send_to_kafka,
    shutdown_requested,
    flush_all,
)

logger = get_logger("<source>_producer")

KAFKA_BOOTSTRAP = os.getenv("KAFKA_SERVERS", "localhost:9092")
KAFKA_TOPIC = os.getenv("KAFKA_TOPIC", "social-media-topic")
POLL_INTERVAL = int(os.getenv("POLL_INTERVAL", "60"))


def run() -> None:
    install_shutdown_hook()
    logger.info("<Source> Producer starting")

    producer = make_producer(KAFKA_BOOTSTRAP)
    seen: set[str] = set()
    stats = StatsTracker()

    try:
        while not shutdown_requested():
            # TODO: Fetch data from source API
            # TODO: Build record dict matching the schema:
            #   {
            #       "comment_id": "<unique_id>",
            #       "author": "<author_name>",
            #       "body": "<text_content>",
            #       "created_utc": <unix_timestamp>,
            #       "subreddit": "<source_name>",
            #   }

            # Send to Kafka
            if send_to_kafka(producer, KAFKA_TOPIC, record, logger):
                stats.ok()
            else:
                stats.fail()

            stats.log_summary(logger)
            time.sleep(POLL_INTERVAL)

    except Exception as exc:
        logger.error("Poll error: %s", exc)
    finally:
        flush_all()
        stats.log_summary(logger)


if __name__ == "__main__":
    run()
```

### Step 2: Update Configuration

Add required environment variables to:
- `.env.example` (defaults + documentation)
- Relevant Docker Compose service (base or `docker-compose.prod.yml` overlay)

### Step 3: Register in Documentation

- Add to the producer table in `QUICKSTART.md`
- Add to the producer table in `docs/ARCHITECTURE.md`
- Add usage example to `docs/DEPLOYMENT.md` (environment variables)

### Step 4: Write Tests

Create tests in `tests/test_producers.py`:

```python
class Test<Source>Producer:
    """Verify <source> producer logic."""

    def test_producer_sends_record_to_kafka(self, mocker):
        """Test that fetched data is sent to Kafka."""
        # Mock external API calls
        # Mock Kafka producer
        # Run the collection logic
        # Assert send_to_kafka was called with correct data
```

### Record Schema

All producers must emit records with this schema:

```python
{
    "comment_id": str,       # Unique identifier, prefixed by source (e.g., "src_123")
    "author": str,           # Author/username of the content
    "body": str,             # The text content (max 2000 chars)
    "created_utc": float,    # Unix timestamp of original post
    "subreddit": str,        # Source category (e.g., source name, subreddit)
}
```

---

## Adding a New Crawl Command

Crawl commands are parsed in `src/crawler/crawler_service.py` (`process_command`). Add a new command by:

1. Add a new regex branch and handler method in `CrawlerService`
2. The handler returns a dict with `text` (message to the dashboard) and `type` (`crawl_response` for sync results, `crawl_update` for background completion)
3. Trigger it from the dashboard crawl bar: `{"type":"crawl","command":"<your command>"}`

```python
# in CrawlerService.process_command
m = re.match(r"crawl\s+special\s+(.+?)$", msg, re.I)
if m:
    return cls._handle_special(m.group(1).strip())
```

---

## Adding or Updating Documentation

- All documentation lives in `docs/` directory as Markdown files
- Keep API documentation in sync with code changes
- Run `ruff` on any code examples in documentation
- Update the main `README.md` if adding major features
- For architectural changes, update `ARCHITECTURE.md` diagrams

---

## Getting Help

- Open an issue for bugs or feature requests
- Check existing issues before creating a new one
- For urgent operational issues, see [RUNBOOK.md](RUNBOOK.md)

---

## Related Documentation

- [Architecture Overview](ARCHITECTURE.md)
- [API Reference](API.md)
- [Deployment Guide](DEPLOYMENT.md)
- [Runbook](RUNBOOK.md)
- [Quickstart Guide](../QUICKSTART.md)
