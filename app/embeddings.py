"""Embeddings en local con multilingual-e5-small (gratis y sin clave)."""

import hashlib
import re
import threading
import unicodedata
from functools import lru_cache

import numpy as np

from app.config import get_settings

DIMENSION = 384
MODELO_PRUEBAS = "pruebas"
_cerrojo = threading.Lock()


class ModeloPruebas:
    """Sustituto sin red ni descargas para los tests: cuenta raíces de palabras.

    No entiende el significado, así que no sirve para medir la calidad del RAG.
    """

    def encode(self, textos: list[str], **_) -> np.ndarray:
        vectores = np.zeros((len(textos), DIMENSION), dtype=np.float32)
        for fila, texto in enumerate(textos):
            plano = unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode()
            for palabra in re.findall(r"[a-z0-9]{3,}", plano):
                resumen = hashlib.md5(palabra[:6].encode(), usedforsecurity=False).digest()
                vectores[fila, int.from_bytes(resumen[:4]) % DIMENSION] += 1
        normas = np.linalg.norm(vectores, axis=1, keepdims=True)
        return vectores / np.where(normas == 0, 1, normas)


@lru_cache
def _modelo():
    nombre = get_settings().embeddings_model
    if nombre == MODELO_PRUEBAS:
        return ModeloPruebas()
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(nombre)


def _vectores(textos: list[str]) -> np.ndarray:
    with _cerrojo:  # evita que varios hilos carguen el modelo a la vez
        modelo = _modelo()
    return modelo.encode(textos, normalize_embeddings=True)


def embeber_pasajes(textos: list[str]) -> np.ndarray:
    # Los modelos E5 se entrenaron con estos prefijos: sin ellos, la búsqueda empeora.
    return _vectores([f"passage: {t}" for t in textos])


def embeber_consulta(texto: str) -> np.ndarray:
    return _vectores([f"query: {texto}"])[0]
