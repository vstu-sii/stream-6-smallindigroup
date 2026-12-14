"""Private static-training-prefix KV reuse, never caches a current review in the prefix."""

import copy
import hashlib
import os
import tempfile
from pathlib import Path


class PrefixCache:
    def __init__(self, model, tokenizer, directory=None, signature=""):
        self.directory = Path(directory) if directory else None
        self.signature = signature
        self.last_event = "none"
        self.model = model
        self.tokenizer = tokenizer
        self.key = None
        self.cache = None
        self.tokens = []

    def prepare(self, messages):
        import mlx.core as mx
        from mlx_lm.models.cache import make_prompt_cache
        from mlx_lm.generate import generation_stream

        encoded = self.tokenizer.apply_chat_template(
            messages, tokenize=True, add_generation_prompt=True, enable_thinking=False
        )
        # Chat templates can treat the last assistant differently. Preserve all roles
        # and derive the static prefix from two synthetic LAST-user bodies, never data.
        references = []
        for content in ["{}", "[]"]:
            static_messages = [dict(message) for message in messages]
            static_messages[-1]["content"] = content
            references.append(
                self.tokenizer.apply_chat_template(
                    static_messages,
                    tokenize=True,
                    add_generation_prompt=True,
                    enable_thinking=False,
                )
            )
        prefix = []
        for left, right in zip(*references):
            if left != right:
                break
            prefix.append(left)
        if not prefix or len(prefix) >= len(encoded):
            raise ValueError("INVALID_STATIC_PREFIX")
        if encoded[: len(prefix)] != prefix:
            raise ValueError("PREFIX_TOKEN_MISMATCH")
        key = hashlib.sha256((self.signature + str(prefix)).encode()).hexdigest()
        built = False
        if key != self.key:
            from mlx_lm.models.cache import save_prompt_cache, load_prompt_cache

            path = (
                self.directory / ("static-prefix-" + key + ".safetensors")
                if self.directory
                else None
            )
            cache = None
            if path and path.is_file():
                loaded, metadata = load_prompt_cache(str(path), return_metadata=True)
                if metadata != {"key": key, "signature": self.signature} or any(
                    layer.offset != len(prefix) for layer in loaded
                ):
                    raise RuntimeError("INVALID_PREFIX_CACHE_METADATA")
                cache = loaded
                self.last_event = "disk_hit"
            if cache is None:
                cache = make_prompt_cache(self.model)
                with mx.stream(generation_stream):
                    for offset in range(0, len(prefix), 2048):
                        self.model(
                            mx.array(prefix[offset : offset + 2048])[None], cache=cache
                        )
                        mx.eval([layer.state for layer in cache])
                self.last_event = "built"
                if path:
                    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    fd, temporary = tempfile.mkstemp(
                        dir=path.parent, prefix="prefix-tmp-", suffix=".safetensors"
                    )
                    os.close(fd)
                    try:
                        save_prompt_cache(
                            temporary,
                            cache,
                            metadata={"key": key, "signature": self.signature},
                        )
                        os.chmod(temporary, 0o600)
                        os.replace(temporary, path)
                    finally:
                        if os.path.exists(temporary):
                            os.unlink(temporary)
            self.cache = cache
            self.tokens = prefix
            self.key = key
            built = True
        # MLX cache layers update in place. Copy arrays and metadata; never share a mutable layer.
        if not built:
            self.last_event = "memory_hit"
        cloned = copy.deepcopy(self.cache)
        return encoded[len(prefix) :], cloned, len(encoded), len(prefix), built
