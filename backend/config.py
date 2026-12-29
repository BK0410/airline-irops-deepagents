"""Model selection. Swap providers in .env; nothing else in the code changes."""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")
PROVIDER = os.getenv("LLM_PROVIDER", "azure").lower()


def model_name() -> str:
    return os.getenv("BEDROCK_MODEL_ID", "") if PROVIDER == "bedrock" else os.getenv("AZURE_OPENAI_MODEL", "")


def build_model(effort: str = "low"):
    if PROVIDER == "bedrock":
        from langchain_aws import ChatBedrockConverse

        return ChatBedrockConverse(model=os.environ["BEDROCK_MODEL_ID"], region_name=os.getenv("AWS_REGION", "us-east-1"))
    if PROVIDER != "azure":
        raise RuntimeError(f"LLM_PROVIDER must be 'azure' or 'bedrock', not '{PROVIDER}'")
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        model=os.environ["AZURE_OPENAI_MODEL"], base_url=os.environ["AZURE_OPENAI_BASE_URL"],
        api_key=os.environ["AZURE_OPENAI_API_KEY"], use_responses_api=True,
        reasoning={"effort": effort, "summary": "auto"}, timeout=180, max_retries=8,
    )
