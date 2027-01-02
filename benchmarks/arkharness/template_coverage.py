"""Audit static template coverage separately from classifier eligibility and accuracy."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

import numpy as np


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def inventory(data):
    visible, hidden, backups = {}, {}, {}
    for rec in read(data / "chess.json").values():
        if rec.get("charId") and not rec.get("isGolden"):
            (hidden if rec["isHidden"] else visible)[rec["charId"]] = rec["name"]
    for rec in read(data / "backups.json")["units"].values():
        if rec.get("charId"):
            backups[rec["charId"]] = rec["name"]
    items = {r["iconId"] for r in read(data / "items.json").values() if r.get("iconId")}
    return {"regular": visible, "backup": backups, "hidden": hidden}, items


def usable(masks):
    # Same weighted opaque area as ArkHarness PoseTemplates.
    alpha = np.clip((masks.astype(np.float32) - 114) / 141, 0, 1)
    alpha[:, 4:9, :4] *= .1
    alpha[:, -2:] *= .38
    return alpha.sum((1, 2)) >= 15 * 18 / 4


def patterns(ids, vectors):
    if len(ids) != len(vectors) or not len(vectors):
        raise ValueError("Mismatched card IDs and artwork")
    owners = {}
    for uid, tile in zip(ids, vectors, strict=True):
        owners.setdefault(tile.tobytes(), set()).add(uid)
    return dict(entries=len(ids), ids=len(set(ids)), unique=len(owners),
                shared_by_multiple_ids=sum(len(x) > 1 for x in owners.values()))


def summary(roster, ids, names, model=None):
    result = dict(catalog=len(roster), portraits=len(set(roster) & ids), usable_pose=len(set(roster.values()) & names))
    if model is not None:
        vocab = set(model["vocab"][1:])
        protected = set(model["summons"]) | set(model["substitutes"])
        eligible = set(roster.values()) & vocab & names
        result.update(in_vocabulary=len(set(roster.values()) & vocab), eligible=len(eligible - protected))
    return result


def check_sources(paths, labels):
    poses = []
    for path in paths:
        with np.load(path, allow_pickle=False) as source:
            rows = source["names"]
            if rows.ndim != 2 or rows.shape[1] != 3 or rows.dtype.kind != "U":
                raise ValueError("Need three columns for name, appearance and view")
            poses.extend(rows.tolist())
    if [name for name, _, _ in poses] != labels:
        raise ValueError("Pose order or count differs from the supplied render packs")
    views = {(name, skin, view) for name, skin, view in poses}
    if any(view not in ("front", "back") for _, _, view in views):
        raise ValueError("Unknown pose direction")
    front, back = ({(n, s) for n, s, v in views if v == view} for view in ("front", "back"))
    return dict(looks=len(front | back), front=len(front), back=len(back), front_only=len(front - back),
                back_only=len(back - front), poses=len(labels), additional_samples=len(labels) - len(views))


def audit(static, data, meta=None, sources=()):
    rosters, items = inventory(data)
    model = read(meta) if meta else None
    folder = static / "recognition"
    files = {n: folder / f"{n}-templates.npz" for n in ("shop", "reward", "pose")}
    report = {"sha256": {key: sha256(path.read_bytes()).hexdigest() for key, path in files.items()}}
    with np.load(files["shop"], allow_pickle=False) as s, np.load(files["reward"], allow_pickle=False) as r:
        if s["version"].item() != 1 or r["version"].item() != 1:
            raise ValueError("Unsupported card format")
        ids = s["portrait_ids"].tolist()
        if ids != r["portrait_labels"].tolist():
            raise ValueError("Reward and shop portraits have different IDs or order")
        report["shop"] = patterns(ids, s["portrait_cards"])
        report["reward"] = patterns(ids, r["portrait"])
        icons = set(s["item_labels"].tolist())
        if (len(icons) != len(s["item_labels"]) or s["item_cards"].shape != (len(icons), 2, 625, 3)
                or s["item_cards"].dtype != np.uint8):
            raise ValueError("Bad equipment samples")
        normal = {row["iconId"] for row in read(data / "items.json").values()
                  if row.get("iconId") and not row.get("isGolden")}
        report["equipment"] = dict(required=len(items), indexed=len(icons), covered=len(items & icons),
                                   with_non_golden_form=len(normal), golden_only=len(items - normal))
        report["observed"] = dict(samples=len(r["observed"]), labels=len(set(r["observed_labels"])))
        report["controls"] = dict(shop=sum(k.startswith("ui_") for k in s.files),
                                  reward=sum("ui_" + k in s.files for k in r.files))
    with np.load(files["pose"], allow_pickle=False) as p:
        labels = p["labels"].tolist()
        n = len(labels)
        masks = p["masks"]
        v = p["version"].item()
        offsets = np.zeros(n, np.uint8) if v == 1 else p["offsets"]
        if (v not in (1, 2) or masks.shape != (n, 15, 18) or masks.dtype != np.uint8
                or p["images"].shape != (n, 15, 18, 3) or p["images"].dtype != np.int16
                or offsets.shape != (n,) or offsets.dtype != np.uint8 or not np.isin(offsets, (0, 24)).all()):
            raise ValueError("Bad pose pack")
        keep = usable(masks)
        names = set(p["labels"][keep].tolist())
        report["pose"] = dict(entries=n, usable=int(keep.sum()), lower=int((offsets == 24).sum()),
                              names=len(set(labels)), usable_names=len(names))
        if sources:
            report["source_views"] = check_sources(sources, labels)
    report["groups"] = {k: summary(rows, set(ids), names, model) for k, rows in rosters.items()}
    return report


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--static", required=True, type=Path, help="ArkHarness-static root")
    cli.add_argument("--data", type=Path, help="Alternative game data directory")
    cli.add_argument("--field-meta", type=Path, help="ArkHarness field_meta.json")
    cli.add_argument("--render-pack", type=Path, action="append", help="Optional ordered local pose sources")
    cli.add_argument("--strict", action="store_true", help="Fail on missing catalog images, masks or icons")
    args = cli.parse_args()
    data = args.data or args.static / "data/act3autochess-v3_1_2"
    report = audit(args.static, data, args.field_meta, args.render_pack)
    print(json.dumps(report, indent=2, sort_keys=True))
    if args.strict and (report["equipment"]["required"] != report["equipment"]["covered"]
                        or report["pose"]["usable"] != report["pose"]["entries"]
                        or any(r["catalog"] != r["portraits"] or r["catalog"] != r["usable_pose"]
                               for r in report["groups"].values())):
        raise SystemExit("The supplied catalog has uncovered art")


if __name__ == "__main__":
    main()
