"""Collector registry: importing this package registers every collector type."""
from . import github, hackernews, huggingface, reddit, rss, sitemap  # noqa: F401  (registration side effects)
from .base import REGISTRY, make_client

__all__ = ["REGISTRY", "make_client"]
