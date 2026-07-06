from typing import Optional

HF_HOSTS = {"https://api-inference.huggingface.co", "https://huggingface.co"}

def _looks_like_hf(kwargs) -> bool:
    # Avoid hardcoding model names; infer via provider/base_url.
    provider = (kwargs.get("provider") or kwargs.get("custom_llm_provider") or "").lower()
    if provider in {"huggingface", "hf"}:
        return True
    base_url = (kwargs.get("base_url") or "").lower()
    return any(h in base_url for h in HF_HOSTS)

def normalize_model_id(kwargs: dict) -> None:
    """
    Mutates kwargs['model'] in-place if the provider's scheme requires it.
    No hardcoded model IDs; only provider/host heuristics.
    """
    model = kwargs.get("model")
    if not isinstance(model, str):
        return

    # Hugging Face expects 'huggingface/<repo-id>' on some LiteLLM paths.
    if _looks_like_hf(kwargs):
        if not model.startswith("huggingface/"):
            kwargs["model"] = f"huggingface/{model}"
