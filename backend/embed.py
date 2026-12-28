"""
Turns text into the vectors that search compares (all-MiniLM-L6-v2).

It runs on onnxruntime, which ChromaDB needs anyway. The usual way, sentence-transformers,
gives the same vectors but brings PyTorch: about 1 GB more to install, and it can crash
on a Mac when several threads use it at once. This is safe to use from any thread.
"""
import numpy as np
import onnxruntime
from huggingface_hub import hf_hub_download
from tokenizers import Tokenizer

from config import EMBED_MODEL, EMBED_REVISION

MAX_TOKENS:int = 256        # the model reads no more than this, special tokens included
SPECIAL_TOKENS:int = 2      # one at the start and one at the end


class Embedder:
    def __init__(self) -> None:
        # With an exact revision, files that were downloaded before need no network
        def download(name:str) -> str:
            return hf_hub_download(EMBED_MODEL, name, revision=EMBED_REVISION)

        self.session = onnxruntime.InferenceSession(
            download("onnx/model.onnx"), providers=["CPUExecutionProvider"])
        self.tokenizer = Tokenizer.from_file(download("tokenizer.json"))
        self.tokenizer.enable_truncation(MAX_TOKENS)
        self.tokenizer.enable_padding()
        self.counter = Tokenizer.from_file(download("tokenizer.json"))   # counts all of a long text
        self.counter.no_truncation()
        self.counter.no_padding()

    def count_tokens(self, text:str) -> int:
        """Length of a text in the model's tokens, without the special ones."""
        return len(self.counter.encode(text, add_special_tokens=False).ids)

    def encode(self, texts:list[str], batch:int = 64) -> np.ndarray:
        """One vector of length 1 per text, so a dot product is the cosine similarity."""
        vectors = np.zeros((len(texts), 384), dtype=np.float32)
        # Similar lengths together: a batch is padded to its longest text
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        for start in range(0, len(order), batch):
            part = order[start:start + batch]
            encoded = self.tokenizer.encode_batch([texts[i] for i in part])
            ids = np.array([e.ids for e in encoded], dtype=np.int64)
            mask = np.array([e.attention_mask for e in encoded], dtype=np.int64)
            hidden = self.session.run(None, {
                "input_ids": ids, "attention_mask": mask, "token_type_ids": np.zeros_like(ids),
            })[0]
            # The average over the real tokens, not the padding
            weights = mask[..., None]
            mean = (hidden * weights).sum(axis=1) / weights.sum(axis=1)
            vectors[part] = mean / np.linalg.norm(mean, axis=1, keepdims=True)
        return vectors
