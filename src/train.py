"""Train the character LSTM on prepared training passwords."""

from __future__ import annotations

import argparse
import json
import math
import random
from pathlib import Path
import time

import torch
from torch import nn
from torch.optim import Adam
from torch.utils.data import DataLoader, TensorDataset

from .model import LSTMPasswordModel, make_batch, read_passwords
from .tokenizer import CharacterTokenizer


def select_device(requested: str) -> torch.device:
    if requested == "cpu":
        return torch.device("cpu")
    if requested == "mps" and torch.backends.mps.is_available():
        return torch.device("mps")
    if requested == "cuda" and torch.cuda.is_available():
        return torch.device("cuda")
    return torch.device("cpu")


def evaluate(model, password_batches, tokenizer, pad_id, device):
    model.eval()
    loss_sum = 0.0
    token_count = 0
    criterion = nn.CrossEntropyLoss(ignore_index=pad_id, reduction="sum")
    with torch.no_grad():
        for inputs, targets in password_batches:
            inputs = inputs.to(device)
            targets = targets.to(device)
            logits = model(inputs)
            loss_sum += criterion(logits.reshape(-1, tokenizer.vocab_size), targets.reshape(-1)).item()
            token_count += (targets != pad_id).sum().item()
    loss = loss_sum / max(token_count, 1)
    return loss, math.exp(min(loss, 20))


def train(
    train_path,
    val_path,
    tokenizer_path,
    output,
    *,
    epochs=3,
    batch_size=256,
    embedding_dim=128,
    hidden_size=256,
    num_layers=2,
    dropout=0.2,
    learning_rate=0.001,
    seed=42,
    device_name="cpu",
):
    random.seed(seed)
    torch.manual_seed(seed)
    device = select_device(device_name)
    tokenizer = CharacterTokenizer.load(tokenizer_path)
    train_passwords = read_passwords(train_path)
    val_passwords = read_passwords(val_path)
    max_length = 66

    model = LSTMPasswordModel(
        vocab_size=tokenizer.vocab_size,
        embedding_dim=embedding_dim,
        hidden_size=hidden_size,
        num_layers=num_layers,
        dropout=dropout,
        pad_id=tokenizer.pad_id,
    ).to(device)

    criterion = nn.CrossEntropyLoss(ignore_index=tokenizer.pad_id)
    optimizer = Adam(model.parameters(), lr=learning_rate)

    def batches(passwords, shuffle):
        rows = list(passwords)
        if shuffle:
            random.shuffle(rows)
        result = []
        for start in range(0, len(rows), batch_size):
            batch_passwords = rows[start:start + batch_size]
            result.append(make_batch(batch_passwords, tokenizer, max_length, device))
        return result

    val_batches = batches(val_passwords, False)
    history = []
    best_val_loss = float("inf")
    started = time.time()
    for epoch in range(1, epochs + 1):
        model.train()
        epoch_loss = 0.0
        seen = 0
        for inputs, targets in batches(train_passwords, True):
            optimizer.zero_grad()
            logits = model(inputs)
            loss = criterion(logits.reshape(-1, tokenizer.vocab_size), targets.reshape(-1))
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            non_pad_tokens = (targets != tokenizer.pad_id).sum().item()
            epoch_loss += loss.item() * non_pad_tokens
            seen += non_pad_tokens
        train_loss = epoch_loss / max(seen, 1)
        val_loss, val_perplexity = evaluate(model, val_batches, tokenizer, tokenizer.pad_id, device)
        history.append({"epoch": epoch, "train_loss": train_loss,
                        "val_loss": val_loss, "val_perplexity": val_perplexity})
        print(
            f"Epoch {epoch}/{epochs}: train_loss={train_loss:.4f} "
            f"val_loss={val_loss:.4f} val_perplexity={val_perplexity:.2f}",
            flush=True,
        )

        if val_loss < best_val_loss:
            best_val_loss = val_loss
            output.mkdir(parents=True, exist_ok=True)
            torch.save({
                "model_state": model.state_dict(),
                "config": {
                    "vocab_size": tokenizer.vocab_size,
                    "embedding_dim": embedding_dim,
                    "hidden_size": hidden_size,
                    "num_layers": num_layers,
                    "dropout": dropout,
                    "pad_id": tokenizer.pad_id,
                },
                "training": {
                    "seed": seed,
                    "epochs": epochs,
                    "batch_size": batch_size,
                    "learning_rate": learning_rate,
                    "train_passwords": len(train_passwords),
                    "val_passwords": len(val_passwords),
                    "max_password_length": 64,
                    "device": str(device),
                },
                "history": history,
            }, output / "model.pt")

    (output / "training.json").write_text(
        json.dumps({
            "seed": seed,
            "device": str(device),
            "epochs": epochs,
            "train_passwords": len(train_passwords),
            "val_passwords": len(val_passwords),
            "history": history,
            "best_val_loss": best_val_loss,
            "elapsed_seconds": round(time.time() - started, 3),
        }, indent=2) + "\n",
        encoding="utf-8",
    )
    return history[-1]


def main():
    parser = argparse.ArgumentParser(description="Trening LSTM dla haseł.")
    parser.add_argument("--train", type=Path, default=Path("data/processed/train.txt"))
    parser.add_argument("--val", type=Path, default=Path("data/processed/val.txt"))
    parser.add_argument("--tokenizer", type=Path, default=Path("data/processed/tokenizer.json"))
    parser.add_argument("--output", type=Path, default=Path("artifacts/model"))
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--batch-size", type=int, default=256)
    parser.add_argument("--embedding-dim", type=int, default=128)
    parser.add_argument("--hidden-size", type=int, default=256)
    parser.add_argument("--num-layers", type=int, default=2)
    parser.add_argument("--dropout", type=float, default=0.2)
    parser.add_argument("--learning-rate", type=float, default=0.001)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--device", choices=["cpu", "mps", "cuda"], default="mps")
    args = parser.parse_args()
    if args.output.exists():
        parser.error(f"Folder {args.output} już istnieje. Wybierz nowy folder wyniku.")
    try:
        train(
            args.train, args.val, args.tokenizer, args.output,
            epochs=args.epochs, batch_size=args.batch_size,
            embedding_dim=args.embedding_dim, hidden_size=args.hidden_size,
            num_layers=args.num_layers, dropout=args.dropout,
            learning_rate=args.learning_rate, seed=args.seed,
            device_name=args.device,
        )
    except (OSError, ValueError, RuntimeError) as error:
        parser.error(str(error))
    print(f"Gotowe: {args.output}")


if __name__ == "__main__":
    main()
