"""
Embedding Service for EmbeddingGemma model.
Handles model loading and embedding generation.
"""

import os
import json
import logging
from typing import List, Optional
import numpy as np

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class EmbeddingService:
    """Singleton service for generating embeddings using EmbeddingGemma."""

    _instance = None
    _model = None
    _model_name = "google/embeddinggemma-300m"
    _embedding_dim = 768

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(EmbeddingService, cls).__new__(cls)
        return cls._instance

    def __init__(self):
        if self._model is None:
            self._load_model()

    def _load_model(self):
        """Load the EmbeddingGemma model."""
        try:
            logger.info(f"Loading EmbeddingGemma model: {self._model_name}")

            # Import here to avoid loading on module import
            from sentence_transformers import SentenceTransformer

            # Check if model is pre-downloaded in container
            model_path = os.environ.get("MODEL_PATH", "/var/task/models")

            # Load from local path - model should be baked into container
            model_full_path = os.path.join(model_path, "google", "embeddinggemma-300m")
            self._model = SentenceTransformer(
                model_full_path,
                device="cpu",  # Lambda uses CPU
            )
            logger.info("Model loaded from local path")

            logger.info("Model loaded successfully")

        except Exception as e:
            logger.error(f"Failed to load model: {e}")
            raise

    def generate_embedding(self, text: str) -> List[float]:
        """
        Generate embedding for a single text.

        Args:
            text: Input text to embed

        Returns:
            List of floats representing the embedding vector
        """
        if not text or not isinstance(text, str):
            raise ValueError("Text must be a non-empty string")

        if self._model is None:
            raise RuntimeError("Model not loaded")

        try:
            # Generate embedding
            embedding = self._model.encode(
                text, convert_to_numpy=True, normalize_embeddings=True
            )

            # Convert to list
            return embedding.tolist()

        except Exception as e:
            logger.error(f"Error generating embedding: {e}")
            raise

    def generate_embeddings(self, texts: List[str]) -> List[List[float]]:
        """
        Generate embeddings for multiple texts.

        Args:
            texts: List of input texts to embed

        Returns:
            List of embedding vectors
        """
        if not texts:
            raise ValueError("Texts list cannot be empty")

        if self._model is None:
            raise RuntimeError("Model not loaded")

        try:
            # Generate embeddings in batch
            embeddings = self._model.encode(
                texts, convert_to_numpy=True, normalize_embeddings=True, batch_size=8
            )

            # Convert to list of lists
            return embeddings.tolist()

        except Exception as e:
            logger.error(f"Error generating embeddings: {e}")
            raise

    @property
    def embedding_dimension(self) -> int:
        """Return the embedding dimension."""
        return self._embedding_dim

    @property
    def model_name(self) -> str:
        """Return the model name."""
        return self._model_name


# Global instance
_embedding_service: Optional[EmbeddingService] = None


def get_embedding_service() -> EmbeddingService:
    """Get or create the embedding service singleton."""
    global _embedding_service
    if _embedding_service is None:
        _embedding_service = EmbeddingService()
    return _embedding_service
