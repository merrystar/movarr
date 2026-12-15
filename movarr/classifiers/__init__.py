"""Classification package: primary metadata providers (TMDB, etc.), AI decision providers, and pipeline."""

from .ai import (
    AIDecisionRouter,
    AnthropicProvider,
    BaseDecisionProvider,
    GeminiClassifier,
    GeminiDecisionsProvider,
    JevDecisionProvider,
    NullDecisionProvider,
    OpenAICompatibleProvider,
    OpenAIDecisionsProvider,
    _build_json_classification_prompt,
    _extract_json_object,
    _normalize_json_decision,
    build_category_choice_map,
)
from .base import (
    IMDB_GENRE_NAMES,
    TMDB_GENRE_NAMES,
    BaseMetadataProvider,
    expand_genre_tokens,
    normalize_genre_list,
    normalize_genre_name,
    title_similarity,
)
from .imdb import IMDbClient
from .metadata_router import MetadataRouter
from .pipeline import Classification, classify_item
from .tmdb import TMDBClient


def build_metadata_router(cfg, settings, session) -> MetadataRouter:
    """Create the default ordered primary metadata router (TMDB -> IMDb/OMDb)."""
    return MetadataRouter(
        settings,
        [
            TMDBClient(cfg, settings, session),
            IMDbClient(cfg, settings, session),
        ],
    )


__all__ = [
    "AIDecisionRouter",
    "AnthropicProvider",
    "BaseDecisionProvider",
    "BaseMetadataProvider",
    "Classification",
    "GeminiClassifier",
    "GeminiDecisionsProvider",
    "IMDB_GENRE_NAMES",
    "IMDbClient",
    "JevDecisionProvider",
    "MetadataRouter",
    "NullDecisionProvider",
    "OpenAICompatibleProvider",
    "OpenAIDecisionsProvider",
    "TMDBClient",
    "TMDB_GENRE_NAMES",
    "_build_json_classification_prompt",
    "_extract_json_object",
    "_normalize_json_decision",
    "build_category_choice_map",
    "build_metadata_router",
    "classify_item",
    "expand_genre_tokens",
    "normalize_genre_list",
    "normalize_genre_name",
    "title_similarity",
]
