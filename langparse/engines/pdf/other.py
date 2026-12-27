"""Compatibility import for the original, previously unimplemented adapter."""

from langparse.engines.pdf.paddle import PaddleStructureEngine as PaddleOCRVLEngine

__all__ = ["PaddleOCRVLEngine"]
