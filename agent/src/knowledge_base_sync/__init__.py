"""knowledge-base-sync — self-host knowledge snapshot synchroniser.

Pulls signed Qdrant collection snapshots from the justrtfm knowledge API and
installs them into the local Qdrant instance via atomic alias swaps, keeps the
local Ollama embedding model pinned to the manifest's model, and installs the
attribution filter function into Open WebUI.
"""

__version__ = "0.3.3"

SUPPORTED_PLATFORMS = ("td", "vvvv")
DEFAULT_EMBEDDING_MODEL = "nomic-embed-text"
