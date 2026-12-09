from pydantic import BaseModel, Field

from app.config import settings
from app.llm import get_llm

# The article wording below is the calibrated prompt from run 014, unchanged.
# Order records are a separate block with their own rule: putting both under one
# "sources" wording let an invented refusal pass calibration (see notes, E4).

JUDGE_PROMPT = """You check whether a customer support answer is supported by the help articles it was based on.

Articles:
{context}

Order records the agent looked up for this customer:
{orders}

Customer question: {question}

Answer to check:
{answer}

List every claim in the answer about abhimart's policies, prices, time limits or facts that the articles do not state or directly imply. Offers to help, greetings and questions back to the customer are not claims.

Facts about the customer's own order, such as its status, items, dates or tracking, are checked against the order records instead: they are supported only if an order record states them.

Saying that the agent does not have information on a topic is not a claim, even when it names the topic, such as "I don't have information on whether we offer engraving". Check the rest of the answer as usual: a statement next to it that abhimart does or does not do something is still a claim.

What the agent says about its own abilities, such as "I can't change a delivery address myself", is not a claim. This covers only what the agent itself can do. A statement about what abhimart or "we" offer or allow is still a claim.

A claim is unsupported if it:
- adds a detail or changes a number,
- contradicts the articles,
- says abhimart does not do something, offer something or allow something, unless an article says so. If the articles are silent on a topic, that is not a "no",
- applies a rule to the customer's situation when another article gives a different rule for that situation.

Be strict: an answer is faithful only if every claim passes these checks."""


class FaithfulnessVerdict(BaseModel):
    unsupported_claims: list[str] = Field(
        description="Claims about abhimart's policies or facts that the articles do not support. Empty if none."
    )
    faithful: bool = Field(
        description="True only if every claim about abhimart's policies or facts is supported by the articles."
    )


# Gemma models on the Gemini API have no structured output, so for them the
# verdict is asked for as JSON at the end of the prompt and read from the text.
JSON_INSTRUCTION = """

Reply with only a JSON object, no other text:
{"unsupported_claims": ["each unsupported claim, quoted"], "faithful": true or false}"""


class JudgeReplyNotJson(ValueError):
    """A text-only judge replied without a readable JSON verdict."""


def uses_structured_output(model: str) -> bool:
    return not model.startswith("gemma")


def verdict_from_text(text: str) -> FaithfulnessVerdict:
    """The JSON object in a text reply, ignoring any words or code fences around it."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end < start:
        raise JudgeReplyNotJson(text[:200])
    return FaithfulnessVerdict.model_validate_json(text[start : end + 1])


_judges: dict = {}


def judge_for(model: str):
    if model not in _judges:
        llm = get_llm(model)
        _judges[model] = (
            llm.with_structured_output(FaithfulnessVerdict)
            if uses_structured_output(model)
            else llm
        )
    return _judges[model]


def judge_faithfulness(
    question: str,
    context: str,
    answer: str,
    orders: str = "",
    model: str | None = None,
) -> FaithfulnessVerdict:
    model = model or settings.judge_model
    prompt = JUDGE_PROMPT.format(
        context=context or "None",
        orders=orders or "None",
        question=question,
        answer=answer,
    )
    if uses_structured_output(model):
        return judge_for(model).invoke(prompt)
    return verdict_from_text(judge_for(model).invoke(prompt + JSON_INSTRUCTION).text)
