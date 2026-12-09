"""LLM port: the seam between the app and whatever runs the models.

Adapters: `ollama` (production) and `fake` (tests). Callers depend only on what's here.
"""

from localrag.llm.base import (
    ChatModel,
    Embedder,
    LLMError,
    LLMUnavailable,
    Message,
    ModelNotFound,
)

__all__ = ["ChatModel", "Embedder", "LLMError", "LLMUnavailable", "Message", "ModelNotFound"]
