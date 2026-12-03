from pydantic import BaseModel, Field

from app.llm import get_llm

JUDGE_PROMPT = """You check whether a customer support answer is supported by the help articles it was based on.

Articles:
{context}

Customer question: {question}

Answer to check:
{answer}

List every claim in the answer about abhimart's policies, prices, time limits or facts that the articles do not state or directly imply. Offers to help, greetings and questions back to the customer are not claims.

Saying that the agent does not have information on a topic is not a claim, even when it names the topic, such as "I don't have information on whether we offer engraving". Check the rest of the answer as usual: a statement next to it that abhimart does or does not do something is still a claim.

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


judge = get_llm().with_structured_output(FaithfulnessVerdict)


def judge_faithfulness(question: str, context: str, answer: str) -> FaithfulnessVerdict:
    return judge.invoke(
        JUDGE_PROMPT.format(context=context, question=question, answer=answer)
    )
