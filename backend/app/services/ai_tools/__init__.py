"""AI document tools (contract §3): summary, translation, question, find, OCR review, missing fields,
and the explanation of a document comparison (P2 contract §C2).

``text``     the reviewed document text per page, chunking, retrieval, language detection
``prompts``  the messages (``TOOL: <name>``, untrusted document block, task last) and JSON schemas
``results``  validation of the model's JSON replies and the stored result shapes
``tools``    what each tool does
``worker``   the background worker (AI_CONCURRENCY tasks at once, startup recovery)

Document text reaches the model only through a task the user started with ``consent: true``
(routes/ai_tools.py). The OCR result and the user's corrections are never changed here.
"""

from .prompts import TOOLS
from .worker import AiWorker

__all__ = ["TOOLS", "AiWorker"]
