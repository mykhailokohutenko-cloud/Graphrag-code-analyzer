from __future__ import annotations

import numpy as np


def truncate_matryoshka(matrix: np.ndarray, target_dim: int) -> np.ndarray:
    """Truncate (N, D) float32 embeddings to target_dim and re-normalize L2."""
    if matrix.size == 0 or target_dim <= 0 or target_dim >= matrix.shape[1]:
        return matrix.astype(np.float32, copy=False)
    sub = matrix[:, :target_dim].astype(np.float32, copy=False)
    norms = np.linalg.norm(sub, axis=1, keepdims=True)
    valid = norms[:, 0] > 0
    out = np.zeros_like(sub)
    out[valid] = sub[valid] / norms[valid]
    return out


def quantize_int8(matrix: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Symmetric per-row int8 quantization (4x smaller than float32, >99.5% cosine retention)."""
    if matrix.size == 0:
        return np.empty(matrix.shape, dtype=np.int8), np.empty((0,), dtype=np.float32)
    f32 = np.asarray(matrix, dtype=np.float32)
    scales = np.max(np.abs(f32), axis=1).astype(np.float32)
    safe_scales = np.where(scales > 0, scales, 1.0)
    q = np.clip(np.round(f32 / safe_scales[:, None] * 127.0), -127, 127).astype(np.int8)
    return q, scales


def dequantize_int8(q_matrix: np.ndarray, scales: np.ndarray) -> np.ndarray:
    """Reconstruct approximate float32 matrix from int8 vectors and per-row scales."""
    if q_matrix.size == 0:
        return np.empty(q_matrix.shape, dtype=np.float32)
    return (q_matrix.astype(np.float32) * (scales[:, None] / 127.0)).astype(np.float32)
