"""Generate a unique candidate dictionary from a trained LSTM."""

from __future__ import annotations

import argparse
from pathlib import Path

import torch

from .model import LSTMPasswordModel, sample_password
from .tokenizer import CharacterTokenizer


def generate_candidates(model, tokenizer, device, count, *, temperature=1.0, top_k=50,
                        max_attempts_multiplier=20, seed=42):
    import random

    random.seed(seed)
    torch.manual_seed(seed)
    candidates = set()
    attempts = 0
    max_attempts = count * max_attempts_multiplier
    while len(candidates) < count and attempts < max_attempts:
        password = sample_password(model, tokenizer, device, 64, temperature, top_k)
        attempts += 1
        if password:
            candidates.add(password)
    return candidates, attempts


def load_model(checkpoint_path, tokenizer, device):
    checkpoint = torch.load(checkpoint_path, map_location=device)
    model = LSTMPasswordModel(
        vocab_size=checkpoint["config"]["vocab_size"],
        embedding_dim=checkpoint["config"]["embedding_dim"],
        hidden_size=checkpoint["config"]["hidden_size"],
        num_layers=checkpoint["config"]["num_layers"],
        dropout=0.0,
        pad_id=checkpoint["config"]["pad_id"],
    ).to(device)
    model.load_state_dict(checkpoint["model_state"])
    model.eval()
    return model


def main():
    parser = argparse.ArgumentParser(description="Generowanie słownika kandydatów LSTM.")
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--tokenizer", type=Path, default=Path("data/processed/tokenizer.json"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--count", type=int, default=100000)
    parser.add_argument("--temperature", type=float, default=1.0)
    parser.add_argument("--top-k", type=int, default=50)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--device", choices=["cpu", "mps", "cuda"], default="mps")
    args = parser.parse_args()
    if args.output.exists():
        parser.error(f"Plik {args.output} już istnieje.")
    if args.count < 1 or args.temperature <= 0:
        parser.error("count musi być dodatni, a temperature większa od zera.")
    if args.device == "mps" and torch.backends.mps.is_available():
        device = torch.device("mps")
    elif args.device == "cuda" and torch.cuda.is_available():
        device = torch.device("cuda")
    else:
        device = torch.device("cpu")
    try:
        tokenizer = CharacterTokenizer.load(args.tokenizer)
        model = load_model(args.model, tokenizer, device)
        candidates, attempts = generate_candidates(
            model, tokenizer, device, args.count,
            temperature=args.temperature, top_k=args.top_k, seed=args.seed,
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="ascii", newline="\n") as stream:
            for password in sorted(candidates):
                stream.write(password + "\n")
    except (OSError, ValueError, RuntimeError) as error:
        parser.error(str(error))
    print(f"Zapisano {len(candidates):,} unikalnych kandydatów po {attempts:,} próbach: {args.output}")


if __name__ == "__main__":
    main()
