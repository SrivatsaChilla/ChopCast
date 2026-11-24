"""The transformer trains on whatever accelerator the machine has."""

from __future__ import annotations

from types import SimpleNamespace

from chopcast.models.transformer_distilbert import pick_device


def _torch(cuda: bool, mps: bool):
    return SimpleNamespace(
        cuda=SimpleNamespace(is_available=lambda: cuda),
        backends=SimpleNamespace(mps=SimpleNamespace(is_available=lambda: mps)),
    )


def test_prefers_cuda_then_apple_gpu_then_cpu():
    assert pick_device(_torch(cuda=True, mps=True)) == "cuda"
    assert pick_device(_torch(cuda=False, mps=True)) == "mps"
    assert pick_device(_torch(cuda=False, mps=False)) == "cpu"


class _FakeModel:
    """Records batch sizes; predicts class 1 for every row."""

    device = "cpu"

    def __init__(self):
        self.batch_sizes = []

    def eval(self):
        return self

    def __call__(self, input_ids, attention_mask):
        import torch

        self.batch_sizes.append(len(input_ids))
        logits = torch.zeros(len(input_ids), 2)
        logits[:, 1] = 1.0
        return SimpleNamespace(logits=logits)


def _fake_tokenizer(texts, **_):
    import torch

    return {"input_ids": torch.ones(len(texts), 4, dtype=torch.long),
            "attention_mask": torch.ones(len(texts), 4, dtype=torch.long)}


def test_predict_runs_in_small_batches_so_large_inputs_fit_in_memory():
    from chopcast.models.transformer_distilbert import PREDICT_BATCH, TransformerDistilbert

    model = _FakeModel()
    clf = TransformerDistilbert(model=model, tokenizer=_fake_tokenizer, classes=["Light", "None"],
                                model_version="t", feature_version="f", max_length=8, truncation="head")
    n = PREDICT_BATCH * 2 + 5

    assert list(clf.predict(["x"] * n)) == ["None"] * n
    assert max(model.batch_sizes) == PREDICT_BATCH and sum(model.batch_sizes) == n
    assert clf.predict_proba(["x"] * 3).shape == (3, 2)
