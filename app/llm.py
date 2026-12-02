from langchain_core.rate_limiters import InMemoryRateLimiter
from langchain_google_genai import ChatGoogleGenerativeAI, GoogleGenerativeAIEmbeddings

from app.config import settings
from app.models import EMBEDDING_DIMENSIONS

# The free tier allows 15 chat requests per minute for the whole project.
# One limiter, shared by every chat model in this process (the agent and the
# eval judge), keeps us at 10 per minute, with bursts of up to 3.
REQUESTS_PER_MINUTE = 10
rate_limiter = InMemoryRateLimiter(
    requests_per_second=REQUESTS_PER_MINUTE / 60, max_bucket_size=3
)


def get_llm() -> ChatGoogleGenerativeAI:
    return ChatGoogleGenerativeAI(
        model=settings.gemini_model,
        api_key=settings.gemini_api_key,
        timeout=30,
        max_retries=2,
        rate_limiter=rate_limiter,
    )

def get_embeddings() -> GoogleGenerativeAIEmbeddings:
    return GoogleGenerativeAIEmbeddings(
        model="gemini-embedding-001",
        api_key=settings.gemini_api_key,
        output_dimensionality=EMBEDDING_DIMENSIONS,
    )