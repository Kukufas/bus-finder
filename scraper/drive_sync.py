import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
import requests
from bs4 import BeautifulSoup
 

BASE_DIR = Path(__file__).resolve().parent
RAW_PDFS_DIR = BASE_DIR / "raw_pdfs"
SOURCES_FILE = BASE_DIR / "sources.json"
STATE_FILE = BASE_DIR / "sync_state.json"


def discover_links_from_municipality_page(page_url: str) -> dict[str, str]:
    html = requests.get(page_url, timeout=20).text
    soup = BeautifulSoup(html, "html.parser")
    discovered = {}

    for link in soup.find_all("a", href=True):
        href = link["href"]
        text = link.get_text(" ", strip=True)
        if "drive.google.com" in href:
            match = re.search(r"\b(S\d+)\b", text, re.IGNORECASE)
            if match:
                line_code = match.group(1).upper()
                discovered[line_code] = href

    return discovered


def extract_file_id(url_or_id: str) -> str:
    patterns = [
        r"/file/d/([a-zA-Z0-9_-]+)",
        r"[?&]id=([a-zA-Z0-9_-]+)",
        r"^([a-zA-Z0-9_-]{20,})$",
    ]
    for pattern in patterns:
        match = re.search(pattern, url_or_id.strip())
        if match:
            return match.group(1)
    raise ValueError(f"Nieprawidłowy link lub ID Google Drive: {url_or_id}")


def load_state() -> dict:
    if not STATE_FILE.exists():
        return {}
    return json.loads(STATE_FILE.read_text(encoding="utf-8"))


def save_state(state: dict) -> None:
    STATE_FILE.write_text(
        json.dumps(state, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def download_gdrive_pdf(file_id: str, output_path: Path) -> bytes:
    download_url = f"https://drive.google.com/uc?export=download&id={file_id}"
    response = requests.get(download_url, timeout=30)
    response.raise_for_status()

    content = response.content
    if not content.startswith(b"%PDF"):
        raise RuntimeError(
            f"Pobrany plik (ID: {file_id}) nie jest poprawnym PDF-em. "
            "Sprawdź, czy plik na Google Drive ma ustawiony dostęp publiczny ('Każdy, kto ma link')."
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(content)
    return content


def check_for_updates() -> list[dict]:
    if not SOURCES_FILE.exists():
        raise FileNotFoundError(f"Brak pliku konfiguracyjnego: {SOURCES_FILE}")

    sources: dict[str, str] = json.loads(SOURCES_FILE.read_text(encoding="utf-8"))
    state = load_state()
    changed_files = []

    for line_name, url_or_id in sources.items():
        try:
            file_id = extract_file_id(url_or_id)
            pdf_path = RAW_PDFS_DIR / f"{line_name}.pdf"
            pdf_bytes = download_gdrive_pdf(file_id, pdf_path)

            current_hash = hashlib.sha256(pdf_bytes).hexdigest()
            previous_hash = state.get(line_name, {}).get("sha256")

            if current_hash != previous_hash:
                print(f"[ZMIANA] Linia {line_name}: wykryto nowy lub zaktualizowany rozkład.")
                changed_files.append({
                    "line": line_name,
                    "file_id": file_id,
                    "pdf_path": str(pdf_path),
                    "sha256": current_hash,
                })
            else:
                print(f"[BEZ ZMIAN] Linia {line_name}: rozkład aktualny.")

        except Exception as exc:
            print(f"[BŁĄD] Nie udało się pobrać linii {line_name}: {exc}")

    return changed_files


def mark_as_synced(item: dict) -> None:
    state = load_state()
    state[item["line"]] = {
        "file_id": item["file_id"],
        "sha256": item["sha256"],
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    save_state(state)


if __name__ == "__main__":
    updates = check_for_updates()
    print(f"\nLiczba plików wymagających parsowania: {len(updates)}")