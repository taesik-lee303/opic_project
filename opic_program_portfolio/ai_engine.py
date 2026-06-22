from __future__ import annotations

import concurrent.futures
import os

from google import genai
from google.genai import types


DEFAULT_GCP_PROJECT_ID = "gen-lang-client-0634775384"


def _clean_env_value(value: str | None, default: str) -> str:
    cleaned = str(value or "").strip()
    if not cleaned:
        return default
    placeholder_markers = ("your-", "YOUR_", "your_")
    if any(marker in cleaned for marker in placeholder_markers):
        return default
    return cleaned


GCP_PROJECT_ID = _clean_env_value(os.environ.get("GCP_PROJECT_ID"), DEFAULT_GCP_PROJECT_ID)
os.environ["GCP_PROJECT_ID"] = GCP_PROJECT_ID
GCP_LOCATION = _clean_env_value(os.environ.get("GCP_LOCATION"), "us-central1")

credentials_path = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
if credentials_path and not os.path.exists(credentials_path):
    print(f"[auth] GOOGLE_APPLICATION_CREDENTIALS not found, falling back to ADC: {credentials_path}")
    os.environ.pop("GOOGLE_APPLICATION_CREDENTIALS", None)
if not os.environ.get("GOOGLE_APPLICATION_CREDENTIALS") and os.path.exists("gcp_service_account_key.json"):
    os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = "gcp_service_account_key.json"

client = genai.Client(vertexai=True, project=GCP_PROJECT_ID, location=GCP_LOCATION)

PRIMARY_MODEL = os.environ.get("OPIC_PRIMARY_MODEL", "gemini-2.5-flash")
FALLBACK_MODEL_1 = os.environ.get("OPIC_FALLBACK_MODEL_1", "gemini-2.5-flash-lite")
FALLBACK_MODEL_2 = os.environ.get("OPIC_FALLBACK_MODEL_2", "gemini-2.5-pro")

DATA_STORE_ID = os.environ.get("OPIC_RAG_DATA_STORE_ID", "opic-knowledge-base_1777719100095")
DATA_STORE_LOCATION = os.environ.get("OPIC_RAG_DATA_STORE_LOCATION", "global")
DATA_STORE_COLLECTION = os.environ.get("OPIC_RAG_DATA_STORE_COLLECTION", "default_collection")


def _rag_tool() -> types.Tool:
    datastore = (
        f"projects/{GCP_PROJECT_ID}/locations/{DATA_STORE_LOCATION}"
        f"/collections/{DATA_STORE_COLLECTION}/dataStores/{DATA_STORE_ID}"
    )
    return types.Tool(
        retrieval=types.Retrieval(
            vertex_ai_search=types.VertexAISearch(datastore=datastore)
        )
    )


rag_tool = _rag_tool()


def generate_with_fallback(contents, force_fallback=False, config=None, use_rag=False, system_instruction=None):
    models_to_try = [PRIMARY_MODEL, FALLBACK_MODEL_1, FALLBACK_MODEL_2]
    if force_fallback:
        models_to_try = [FALLBACK_MODEL_1, FALLBACK_MODEL_2]

    request_config = dict(config or {})
    if use_rag:
        request_config["tools"] = [rag_tool]
    if system_instruction:
        request_config["system_instruction"] = system_instruction

    def fetch(model_name):
        try:
            return client.models.generate_content(
                model=model_name,
                contents=contents,
                config=request_config,
            )
        except Exception as exc:
            print(f"[Fallback] {model_name} error: {exc}")
            raise

    executor = concurrent.futures.ThreadPoolExecutor(max_workers=len(models_to_try))
    futures = [executor.submit(fetch, model) for model in models_to_try]
    try:
        last_error = None
        for future in concurrent.futures.as_completed(futures):
            try:
                result = future.result()
                for pending in futures:
                    if pending is not future:
                        pending.cancel()
                return result
            except Exception as exc:
                last_error = exc
        if last_error:
            raise last_error
        raise RuntimeError("No model response returned.")
    finally:
        executor.shutdown(wait=False, cancel_futures=True)
