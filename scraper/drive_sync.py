import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

BASE_DIR = Path(__file__).resolve().parent
RAW_PDFS_DIR = BASE_DIR / "raw_pdfs"
STATE_FILE = BASE_DIR / "sync_state.json"

INDEX_URL = "https://www.skg-skawina.pl/rozklady-jazdy"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    )
}


def discover_line_subpages(index_url: str = INDEX_URL) -> dict[str, str]:
    """Pobiera ze strony głównej rozkładów adresy podstron dla poszczególnych linii (S1–S11)."""
    response = requests.get(index_url, headers=HEADERS, timeout=20)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")

    subpages: dict[str, str] = {}
    for link in soup.find_all("a", href=True):
        full_url = urljoin(index_url, link["href"].strip())
        match = re.search(r"/rozklady-jazdy/(s\d+)(?:-[^/?#]+)?/?$", full_url, re.IGNORECASE)
        if match:
            line_code = match.group(1).upper()
            if line_code not in subpages:
                subpages[line_code] = full_url

    return dict(sorted(subpages.items(), key=lambda item: int(item[0][1:])))


def extract_drive_url_from_subpage(subpage_url: str) -> str | None:
    """Szuka linku Google Drive w odnośnikach <a> lub osadzonym podglądzie <iframe> na podstronie linii."""
    response = requests.get(subpage_url, headers=HEADERS, timeout=20)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")

    for tag in soup.find_all("a", href=True):
        if "drive.google.com" in tag["href"]:
            return tag["href"].strip()

    for iframe in soup.find_all("iframe", src=True):
        if "drive.google.com" in iframe["src"]:
            return iframe["src"].strip()

    return None


def discover_all_sources() -> dict[str, str]:
    """Łączy oba kroki: znajduje podstrony linii i wyciąga z nich linki do Google Drive."""
    subpages = discover_line_subpages(INDEX_URL)
    if not subpages:
        raise RuntimeError(f"Nie znaleziono żadnych podstron linii na {INDEX_URL}")

    discovered: dict[str, str] = {}
    for line_code, subpage_url in subpages.items():
        try:
            drive_url = extract_drive_url_from_subpage(subpage_url)
            if drive_url:
                discovered[line_code] = drive_url
            else:
                print(f"[UWAGA] Brak linku Google Drive na podstronie {subpage_url}")
        except Exception as exc:
            print(f"[BŁĄD] Nie udało się odczytać podstrony {subpage_url}: {exc}")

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
    response = requests.get(download_url, headers=HEADERS, timeout=30)
    response.raise_for_status()

    content = response.content
    if not content.startswith(b"%PDF"):
        raise RuntimeError(
            f"Pobrany plik (ID: {file_id}) nie jest poprawnym PDF-em. "
            "Sprawdź uprawnienia udostępniania pliku na Google Drive."
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(content)
    return content


def check_for_updates() -> list[dict]:
    sources = discover_all_sources()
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