"""Make a separate, intentionally incomplete v1 reward bank for offline rechecks."""
import argparse
from pathlib import Path

import numpy as np


def subset(source, remove, *, keep_titles=True):
    """Omit control templates and every occurrence of the specified operator IDs."""
    if not remove or any(not key for key in remove) or source["version"].shape or source["version"].item() != 1:
        raise ValueError("Select one or more known IDs in a v1 bank")
    if not set(remove).issubset(source["portrait_labels"].tolist()):
        raise ValueError("An ID to exclude does not exist in the portrait bank")
    result = {"version": 1}
    for kind in ("observed", "portrait"):
        labels = source[kind + "_labels"]
        keep = ~np.isin(labels, sorted(remove))
        result[kind + "_labels"] = labels[keep]
        result[kind] = source[kind][keep]
    if len(set(result["portrait_labels"])) < 2:
        raise ValueError("Keep competing portraits")
    if keep_titles:
        labels, widths, strip = (source[k] for k in ("title_labels", "widths", "titles"))
        if (widths.shape != labels.shape or widths.dtype.kind not in "ui" or widths.min() < 1
                or widths.sum() != strip.shape[1]):
            raise ValueError("Invalid title strip")
        keep = ~np.isin(labels, sorted(remove))
        result.update(title_labels=labels[keep], widths=widths[keep], titles=strip[:, np.repeat(keep, widths)])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True, help="New NPZ, never a production index")
    parser.add_argument("--drop-id", action="append", required=True)
    parser.add_argument("--without-titles", action="store_true")
    args = parser.parse_args()
    if args.out.suffix != ".npz" or args.out.exists():
        parser.error("Choose a fresh .npz path")
    with np.load(args.source, allow_pickle=False) as source:
        result = subset(source, args.drop_id, keep_titles=not args.without_titles)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("xb") as out:
        np.savez_compressed(out, **result)
    print(len(set(result["portrait_labels"])), "operator IDs retained")


if __name__ == "__main__":
    main()
