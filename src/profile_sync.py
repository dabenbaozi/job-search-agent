import re
import shutil
from pathlib import Path
from typing import List
import yaml
from docx import Document


def load_input_documents(input_dir: Path) -> List[dict]:
    """读取目录下所有 .txt 和 .docx 文件，返回结构化文档列表。"""
    if not input_dir.exists():
        return []

    docs: List[dict] = []
    for path in sorted(input_dir.iterdir()):
        if not path.is_file() or path.name.startswith("."):
            continue
        suffix = path.suffix.lower()
        if suffix == ".txt":
            text = path.read_text(encoding="utf-8-sig", errors="replace").strip()
            if text:
                docs.append({"name": path.name, "type": "txt", "text": text})
        elif suffix == ".docx":
            doc = Document(str(path))
            parts = [p.text.strip() for p in doc.paragraphs if p.text and p.text.strip()]
            for tbl in doc.tables:
                for row in tbl.rows:
                    cells = [c.text.strip() for c in row.cells if c.text and c.text.strip()]
                    if cells:
                        parts.append(" | ".join(cells))
            text = "\n".join(parts).strip()
            if text:
                docs.append({"name": path.name, "type": "docx", "text": text})
    return docs


def extract_candidate_additions(docs: List[dict], current_profile: dict) -> dict:
    """从上传的 .txt / .docx 文本中提取潜在新增的 Bullet 句子与新数字年份/指标。"""
    existing_bullets = set()
    for exp in current_profile.get("experiences", []):
        for b in exp.get("bullets", []):
            existing_bullets.add(b.get("text", "").strip().lower())
    for proj in current_profile.get("projects", []):
        for b in proj.get("bullets", []):
            existing_bullets.add(b.get("text", "").strip().lower())

    candidate_bullets: List[dict] = []
    candidate_numbers = set()
    allowed_metrics = set(str(m) for m in current_profile.get("allowed_metrics", []))

    for d in docs:
        for raw_line in d["text"].splitlines():
            line = raw_line.strip(" \t-•*")
            if len(line) < 35 or len(line) > 320:
                continue
            if line.isupper():
                continue
            if line.lower() not in existing_bullets:
                candidate_bullets.append({"source": d["name"], "text": line})
            for num in re.findall(r"\b\d{4}\b", line):
                if num not in allowed_metrics:
                    candidate_numbers.add(num)

    return {
        "doc_count": len(docs),
        "doc_names": [d["name"] for d in docs],
        "candidate_bullets": candidate_bullets[:15],
        "candidate_years": sorted(candidate_numbers),
    }


def apply_profile_updates(
    profile_path: Path,
    current_profile: dict,
    selected_bullets: List[dict],
    add_years: List[str],
) -> Path:
    """备份原 profile_bank.yaml 并将用户选中的新 Bullet 与年份白名单写入。"""
    backup_path = profile_path.with_suffix(".yaml.bak")
    shutil.copyfile(profile_path, backup_path)

    updated = yaml.safe_load(profile_path.read_text(encoding="utf-8-sig")) or dict(current_profile)
    if selected_bullets:
        experiences = updated.get("experiences", [])
        if experiences:
            target_exp = experiences[0]
            bullets = target_exp.setdefault("bullets", [])
            existing_texts = {b.get("text", "").strip().lower() for b in bullets}
            for idx, item in enumerate(selected_bullets, start=1):
                txt = item["text"].strip()
                if txt.lower() not in existing_texts:
                    bullets.append({
                        "id": f"synced_bullet_{len(bullets) + idx}",
                        "text": txt,
                    })
                    existing_texts.add(txt.lower())

    if add_years:
        metrics = [str(m) for m in updated.get("allowed_metrics", [])]
        for y in add_years:
            if y not in metrics:
                metrics.append(y)
        updated["allowed_metrics"] = sorted(set(metrics))

    profile_path.write_text(
        yaml.safe_dump(updated, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    return backup_path


def run_profile_sync(
    input_dir: Path,
    profile_path: Path,
    preview_only: bool = False,
    auto_approve_all: bool = False,
) -> None:
    docs = load_input_documents(input_dir)
    if not docs:
        print(f"[Info] No .txt or .docx files found in '{input_dir}'. Place files there and retry.")
        return

    current_profile = yaml.safe_load(profile_path.read_text(encoding="utf-8-sig")) or {}
    extracted = extract_candidate_additions(docs, current_profile)

    print(f"[Scan] Loaded {extracted['doc_count']} input file(s): {', '.join(extracted['doc_names'])}")
    bullets = extracted["candidate_bullets"]
    years = extracted["candidate_years"]

    if not bullets and not years:
        print("[Info] No new candidate bullets or years detected compared to profile_bank.yaml.")
        return

    print(f"\nFound {len(bullets)} candidate bullet(s):")
    for i, b in enumerate(bullets, start=1):
        print(f"  [{i}] ({b['source']}) {b['text']}")

    if years:
        print(f"\nFound new 4-digit year(s) not yet in allowed_metrics: {years}")

    if preview_only:
        print("\n[Preview Mode] profile_bank.yaml was NOT modified. Run with --apply to select and update.")
        return

    chosen_bullets: List[dict] = []
    if bullets:
        if auto_approve_all:
            chosen_bullets = bullets
        else:
            raw_choice = input(
                "\nEnter bullet numbers to add (e.g. 1,3), 'all' for all, or 'none' to skip: "
            ).strip().lower()
            if raw_choice == "all":
                chosen_bullets = bullets
            elif raw_choice and raw_choice != "none":
                indices = set()
                for part in raw_choice.split(","):
                    part = part.strip()
                    if part.isdigit():
                        indices.add(int(part))
                chosen_bullets = [b for idx, b in enumerate(bullets, start=1) if idx in indices]

    chosen_years: List[str] = []
    if years:
        if auto_approve_all:
            chosen_years = years
        else:
            yr_ans = input(f"Add years {years} to allowed_metrics? [y/N]: ").strip().lower()
            if yr_ans == "y":
                chosen_years = years

    if not chosen_bullets and not chosen_years:
        print("[Cancelled] No updates applied to profile_bank.yaml.")
        return

    backup = apply_profile_updates(profile_path, current_profile, chosen_bullets, chosen_years)
    print(f"[Updated] Saved changes to {profile_path} (backup created at {backup.name}).")