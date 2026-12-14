"""LSTM character language model for password generation."""

from __future__ import annotations

import random

import torch
from torch import nn

from .tokenizer import CharacterTokenizer


class LSTMPasswordModel(nn.Module):
    def __init__(
        self,
        vocab_size: int,
        embedding_dim: int = 128,
        hidden_size: int = 256,
        num_layers: int = 2,
        dropout: float = 0.2,
        pad_id: int = 0,
    ):
        super().__init__()
        self.pad_id = pad_id
        self.hidden_size = hidden_size
        self.num_layers = num_layers
        self.embedding = nn.Embedding(vocab_size, embedding_dim, padding_idx=pad_id)
        self.lstm = nn.LSTM(
            embedding_dim,
            hidden_size,
            num_layers=num_layers,
            batch_first=True,
            dropout=dropout if num_layers > 1 else 0.0,
        )
        self.output = nn.Linear(hidden_size, vocab_size)

    def forward(self, input_ids: torch.Tensor) -> torch.Tensor:
        embedded = self.embedding(input_ids)
        hidden, _ = self.lstm(embedded)
        return self.output(hidden)


def read_passwords(path):
    from pathlib import Path

    with Path(path).open("rb") as stream:
        passwords = []
        for raw in stream:
            password = raw.removesuffix(b"\n").removesuffix(b"\r")
            if password:
                passwords.append(password.decode("ascii"))
    return passwords


def make_batch(passwords, tokenizer: CharacterTokenizer, max_length: int, device):
    encoded = [tokenizer.encode(password, pad_to=max_length) for password in passwords]
    tensor = torch.tensor(encoded, dtype=torch.long, device=device)
    return tensor[:, :-1], tensor[:, 1:]


def sample_password(
    model: LSTMPasswordModel,
    tokenizer: CharacterTokenizer,
    device,
    max_length: int = 64,
    temperature: float = 1.0,
    top_k: int = 50,
) -> str:
    model.eval()
    with torch.no_grad():
        generated = [tokenizer.bos_id]
        hidden = None
        for _ in range(max_length):
            input_tensor = torch.tensor([[generated[-1]]], dtype=torch.long, device=device)
            embedded = model.embedding(input_tensor)
            output, hidden = model.lstm(embedded, hidden)
            logits = model.output(output[:, -1, :]).squeeze(0).float()
            logits[tokenizer.pad_id] = float("-inf")
            logits[tokenizer.bos_id] = float("-inf")
            if top_k > 0:
                values, indices = torch.topk(logits, min(top_k, logits.numel()))
                filtered = torch.full_like(logits, float("-inf"))
                filtered.scatter_(0, indices, values)
                logits = filtered
            probabilities = torch.softmax(logits / temperature, dim=-1)
            next_id = torch.multinomial(probabilities, 1).item()
            generated.append(next_id)
            if next_id == tokenizer.eos_id:
                break
    return tokenizer.decode(generated)
