from langchain_core.rate_limiters import InMemoryRateLimiter
from langchain_google_genai import ChatGoogleGenerativeAI, GoogleGenerativeAIEmbeddings

from app.config import settings
from app.models import EMBEDDING_DIMENSIONS

# Each model has its own free-tier quota (AI Studio, 2026-12-09), so each gets
# its own limiter, set below its requests-per-minute limit with bursts of up to 3.
# The Gemma models allow 30 requests a minute but only 16K tokens a minute. A
# judge prompt is up to about 2K tokens with its reply, so 8 a minute stays under.
REQUESTS_PER_MINUTE = {
    "gemini-3.5-flash-lite": 10,  # limit 15 RPM, 500 a day
    "gemini-3.1-flash-lite": 10,  # limit 15 RPM, 500 a day
    "gemma-4-31b-it": 8,  # limit 16K tokens a minute, 14,400 a day
    "gemma-4-26b-a4b-it": 8,  # same
}
DEFAULT_REQUESTS_PER_MINUTE = 3  # the other free models allow 5 a minute, 20 a day

_rate_limiters: dict[str, InMemoryRateLimiter] = {}


def rate_limiter_for(model: str) -> InMemoryRateLimiter:
    """One limiter per model, shared by everything in this process that calls it."""
    if model not in _rate_limiters:
        per_minute = REQUESTS_PER_MINUTE.get(model, DEFAULT_REQUESTS_PER_MINUTE)
        _rate_limiters[model] = InMemoryRateLimiter(
            requests_per_second=per_minute / 60, max_bucket_size=3
        )
    return _rate_limiters[model]


def get_llm(model: str | None = None) -> ChatGoogleGenerativeAI:
    """The agent's model by default; the eval judge passes its own."""
    model = model or settings.gemini_model
    return ChatGoogleGenerativeAI(
        model=model,
        api_key=settings.gemini_api_key,
        timeout=60,
        max_retries=2,
        rate_limiter=rate_limiter_for(model),
    )


def get_embeddings() -> GoogleGenerativeAIEmbeddings:
    return GoogleGenerativeAIEmbeddings(
        model="gemini-embedding-001",
        api_key=settings.gemini_api_key,
        output_dimensionality=EMBEDDING_DIMENSIONS,
    )
