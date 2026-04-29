"""
Method Registry - Register and retrieve different memory methods
"""

from typing import Dict, Type

from src.method.base_method import BaseMethod

import inspect


_METHOD_IMPORTS: Dict[str, tuple[str, str]] = {
    "bm25": ("src.method.bm25", "BM25Method"),
    "embedding": ("src.method.embedding_mem", "EmbeddingMethod"),
    "longcontext": ("src.method.longcontext", "LongContextMethod"),
    "ama_agent": ("src.method.ama_agent", "AMAAgentMethod"),
    "openclaw_native": ("src.method.openclaw_methods", "OpenClawNativeMethod"),
    "openclaw_lossless_claw": ("src.method.openclaw_methods", "OpenClawLosslessClawMethod"),
    "openclaw_openviking": ("src.method.openclaw_methods", "OpenClawOpenVikingMethod"),
}

_METHOD_REGISTRY: Dict[str, Type[BaseMethod]] = {}


def _load_method_class(name: str) -> Type[BaseMethod]:
    if name in _METHOD_REGISTRY:
        return _METHOD_REGISTRY[name]
    if name not in _METHOD_IMPORTS:
        available = ", ".join(_METHOD_IMPORTS.keys())
        raise ValueError(f"Method '{name}' not found. Available methods: {available}")
    module_name, class_name = _METHOD_IMPORTS[name]
    module = __import__(module_name, fromlist=[class_name])
    method_class = getattr(module, class_name)
    if not issubclass(method_class, BaseMethod):
        raise ValueError(f"Method class must inherit from BaseMethod, got {method_class}")
    _METHOD_REGISTRY[name] = method_class
    return method_class


def register_method(name: str, method_class: Type[BaseMethod]) -> None:
    if not issubclass(method_class, BaseMethod):
        raise ValueError(f"Method class must inherit from BaseMethod, got {method_class}")
    _METHOD_REGISTRY[name] = method_class
    print(f"Registered method: {name}")


def get_method(name: str, **kwargs) -> BaseMethod:
    method_class = _load_method_class(name)
    init_params = inspect.signature(method_class.__init__).parameters
    filtered_kwargs = {k: v for k, v in kwargs.items() if k in init_params}
    return method_class(**filtered_kwargs)


def list_methods() -> list:
    return list(_METHOD_IMPORTS.keys())


def get_method_class(name: str) -> Type[BaseMethod]:
    return _load_method_class(name)
