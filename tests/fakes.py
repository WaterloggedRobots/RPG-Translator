from rpgtl.translators import Backend


class FakeBackend(Backend):
    """Deterministic 'translation': fixed words, placeholders kept."""

    name = "fake"
    batch_size = 10

    def __init__(self, drop_placeholders=False):
        super().__init__({})
        self.calls = 0
        self.seen = []
        self.drop = drop_placeholders

    def translate_batch(self, texts, kinds, glossary):
        self.calls += 1
        self.seen.extend(texts)
        out = []
        for t in texts:
            import re
            codes = re.findall(r"\{\d+\}", t)
            words = " ".join(["word"] * max(1, len(t) // 2))
            if self.drop:
                out.append(words)
            else:
                out.append(" ".join(codes[:1]) + " " + words + " " + " ".join(codes[1:]))
        return out
