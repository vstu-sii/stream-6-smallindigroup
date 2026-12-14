"""Private static-training-prefix KV reuse, never caches a current review in the prefix."""

import copy
import hashlib


class PrefixCache:
    def __init__(self, model, tokenizer):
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
        key = hashlib.sha256(str(prefix).encode()).hexdigest()
        built = False
        if key != self.key:
            cache = make_prompt_cache(self.model)
            with mx.stream(generation_stream):
                for offset in range(0, len(prefix), 2048):
                    self.model(
                        mx.array(prefix[offset : offset + 2048])[None], cache=cache
                    )
                    mx.eval([layer.state for layer in cache])
            self.cache = cache
            self.tokens = prefix
            self.key = key
            built = True
        # MLX cache layers update in place. Copy arrays and metadata; never share a mutable layer.
        cloned = copy.deepcopy(self.cache)
        return encoded[len(prefix) :], cloned, len(encoded), len(prefix), built
